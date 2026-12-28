#!/usr/bin/env python3
"""L1 Deterministic Frontend PR Hard-Gate Runner (Python 3.9+ compatible, stdlib only).

Supports:
- Uncommitted working-tree + untracked files by default (clean worktree uses base...HEAD)
- Auto Git base-branch resolution (origin/main -> origin/master -> main -> master) & empty-diff safe exit
- Sub-second Mid-Write single-file mode (--mid --file <relpath>)
- Cross-stack coverage: React, Vue SFC (.vue), Svelte (.svelte), Next.js, Vite, Webpack, Monorepo
- Precision checks:
  * G1_PR_SCOPE: Atomic PR size guard
  * G2_NESTING_DEPTH / G2_CONSOLE_LOG / G2_LONG_FUNCTION: Brace-aware control-flow nesting
  * G3_LAZY_NO_ERROR_BOUNDARY: React.lazy / lazyRetry / Vue defineAsyncComponent / Next.js dynamic()
  * G3_DYNAMIC_IMPORT_NO_CATCH: Depth-aware outer `.catch()` & callsite-scoped error handling
  * G3_SETTIMEOUT_NO_CLEANUP: Scope-aware setTimeout & setInterval cleanup
  * G4_DELETED_IMPORT_SIDE_EFFECT: Transitive side effects, full re-import resolution (.ts/.js/paths/named), escape hatches
  * G5_REPLACED_ASSET_RESIDUAL: Whole-repo scan (incl. Vite root index.html & monorepo), multiline <picture> exempt
  * G6_LAZY_IMPORT_AFTER_SIDE_EFFECT: Generic irreversible calls + dynamically loaded domain packs
  * G7_I18N_FALLBACK_RACE: Unprotected locale fallback inside catch
  * G8_REPO_CHECK_FAILED / G8_TYPECHECK_FAILED / G8_TYPECHECK_UNAVAILABLE: check:* / lint / typecheck / vue-tsc / tsc Project References
  * G9_SUPPRESSION_COMMENT: @ts-ignore / @ts-nocheck / bare eslint-disable anti-bypass
  * G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR: async Promise executor or returning a call inside new Promise()
  * G11_FLOAT_DECIMAL_SCALING: Number()/parseFloat() scaled by 10**decimals precision loss
- Automatic stack-filtered linkage of graduated (compiled_to_l1) postmortems on triggered L1 findings
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

# Re-export shared infrastructure from _lib for 100% backward compatibility
from _lib.audit_plan import (  # noqa: E402, F401
    build_shard_file_map,
    check_g12_single_file_bloat,
    check_g13_forbidden_wire_methods,
    check_g14_external_fetch,
    check_g15_test_silent_return_guard,
    classify_risk_domains,
    compute_audit_sharding,
    extract_shared_contract_digest,
    parse_inline_exemptions,
)
from _lib.config import (  # noqa: E402, F401
    GATE_REGISTRY,
    SKILL_ROOT,
    STRICT_BLOCKING_WARNING_GATES,
    discover_domain_packs,
    read_config_error_boundary_components,
    read_config_first_party_api_hosts,
    read_config_forbidden_wire_methods,
    read_config_gate_allowlist,
    read_config_generated_globs,
    read_config_lazy_helpers,
    read_config_safe_fetch_helpers,
    read_config_thresholds,
)
from _lib.diff_utils import (  # noqa: E402, F401
    collect_clean_added_code,
    collect_clean_modified_code,
    compute_non_ui_logic_loc,
    compute_test_assertion_net_delta,
    detect_ui_micro_edit_files,
    is_generated_file,
    parse_diff_by_file,
)
from _lib.git_env import (  # noqa: E402, F401
    CODE_EXTS,
    EMPTY_TREE_SHA,
    STYLE_EXTS,
    RepoReader,
    _resolve_file_package_dir,
    _strip_dot_slash,
    build_node_env,
    collect_diff_context,
    find_touched_shared_packages,
    git_current_branch,
    git_ref_sha,
    git_run,
    is_git_repo,
    is_strict_clean_worktree,
    is_test_file,
    resolve_base_ref,
    resolve_js_bin,
)
from _lib.js_lexer import (  # noqa: E402, F401
    BARE_IMPORT_RE,
    CTRL_KEYWORDS,
    CTRL_PAREN_KEYWORDS,
    EXPORT_FROM_RE,
    IMPORT_FROM_RE,
    JSONC_TOKEN_RE,
    REGEX_PREFIX_CHARS,
    REGEX_PREFIX_KEYWORDS,
    STYLE_OR_TYPE_SPEC_RE,
    TOP_LEVEL_SIDE_EFFECT_RE,
    _blank_html_comments,
    _extract_balanced_call_args,
    _extract_comment_only_line,
    _extract_fn_param_names,
    _extract_span_text,
    _extract_stmt_from,
    _find_enclosing_call,
    _find_enclosing_function_header,
    _find_enclosing_function_span,
    _is_fn_opening_brace,
    _is_inside_nested_fn_in_try,
    _is_try_opening_brace,
    _is_ts_type_import_at,
    _scan_regex_literal_end,
    analyze_script_blocks,
    analyze_script_structure,
    check_long_added_functions,
    collect_reachable_local_modules,
    extract_bare_imports,
    extract_react_lazy_idents,
    extract_replaced_asset_pairs,
    extract_sfc_scripts,
    extract_static_imports,
    has_outer_promise_catch,
    has_outer_promise_method,
    has_outer_promise_then,
    is_type_only_import_or_export_stmt,
    line_in_ranges,
    load_tsconfig_path_aliases,
    normalize_asset_stem,
    parse_jsonc_file,
    picture_line_ranges,
    resolve_local_import,
    resolve_local_module,
    resolve_tsconfig_paths_alias,
    scan_transitive_side_effects,
    scan_transitive_side_effects_with_reader,
    strip_comments_and_strings,
    strip_comments_only,
    strip_jsonc_comments,
)
from _lib.repo_checks import (  # noqa: E402, F401
    _get_check_timeout,
    _is_bare_tsc_noemit_script,
    _is_missing_binary_failure,
    _is_pure_solution_tsconfig,
    _pkg_has_own_typecheck_script,
    _resolve_tsconfig_reference_targets,
    _run_repo_checks_and_tsc,
)
from detect_stack import (  # noqa: E402, F401
    APP_ENTRY_PATH_RE,
    AUTH_PAYMENT_PATH_RE,
    BUILD_CONFIG_PATH_RE,
    I18N_INIT_PATH_RE,
    ROUTER_PATH_RE,
    classify_tier,
    detect_repo_stack,
)
from match_postmortems import load_graduated_by_gate, match_cases  # noqa: E402
from readonly_probe import load_valid_manual_proofs  # noqa: E402

# Backward-compatible aliases
SIDE_EFFECT_RE = TOP_LEVEL_SIDE_EFFECT_RE
load_path_aliases = load_tsconfig_path_aliases
_is_type_only_import_or_export_stmt = is_type_only_import_or_export_stmt
_normalize_asset_stem = normalize_asset_stem

# Universal irreversible user/payment/commit patterns (domain-specific ones load dynamically from references/domains/*.md)
UNIVERSAL_IRREVERSIBLE_CALLS = [
    "submitOrder",
    "submitPayment",
    "chargeCard",
    "confirmPayment",
    "commitTransaction",
    "executeTransfer",
    "deleteAccount",
    "confirmDelete",
    "authorizePayment",
    "commitMutation",
]

ERROR_BOUNDARY_USAGE_RE = re.compile(
    r"<\s*(?:[A-Za-z_$][\w$.]*)?ErrorBoundary\b"
    r"|\b(?:React\.)?createElement\s*\(\s*(?:[A-Za-z_$][\w$.]*)?ErrorBoundary\b"
    r"|\bwithErrorBoundary\s*\("
    r"|\bonErrorCaptured\s*\("
    r"|\b(?:getDerivedStateFromError|componentDidCatch)\b"
    r"|\berrorElement\s*[:=]"
    r"|[{,]\s*ErrorBoundary\s*:"
    r"|<Route\b[^>]*\bErrorBoundary\s*="
)
ERROR_BOUNDARY_RE = ERROR_BOUNDARY_USAGE_RE
VUE_ROUTER_ON_ERROR_RE = re.compile(r"\.\s*onError\s*\(")
MAIN_ROUTER_ON_ERROR_RE = re.compile(r"\b\w*router\w*\s*\.\s*onError\s*\(", re.IGNORECASE)
REACT_ROUTER_ROOT_RE = re.compile(
    r"\b(?:createBrowserRouter|createHashRouter|createMemoryRouter|createStaticRouter|RouterProvider)\b"
)

PROMISE_SLEEP_RE = re.compile(
    r"\bnew\s+Promise\s*(?:<[^>]*>)?\s*\(\s*\(?\s*([A-Za-z_$][\w$]*)\s*(?:,\s*[A-Za-z_$][\w$]*)?\)?\s*=>\s*\{?\s*(?:return\s+)?(?:(?:window|globalThis|self)\s*\.\s*)?setTimeout\s*\(\s*(?:\1\b|\(\s*\)\s*=>\s*\{?\s*\1\s*\()"
)

SKIP_REPO_DIRS = {"node_modules", "dist", "build", ".next", ".nuxt", ".output", "coverage", ".git", ".code-guard", ".pr-gate"}
ASSET_SEARCH_EXTS = CODE_EXTS | STYLE_EXTS

SOCIAL_META_TAG_RE = re.compile(
    r"<meta\b[^>]*\b(?:og:image(?::secure_url|:url)?|twitter:image(?::src)?)\b[^>]*>",
    re.IGNORECASE,
)

USE_MEMO_CALL_RE = re.compile(r"\b(?:React\.)?useMemo\s*\(")
REACT_LAZY_CALL_RE = re.compile(r"(?<![.\w$])(?:React\.)?lazy\s*\(|(?<![.\w$])lazyRetry\s*\(")
ASYNC_CALLBACK_SCHEDULER_RE = re.compile(
    r"\b(?:setTimeout|setInterval|requestAnimationFrame|requestIdleCallback|queueMicrotask|setImmediate)\s*\("
)
CATCH_CALL_RE = re.compile(r"\.\s*catch\s*\(")
I18N_SWITCH_RE = re.compile(r"\b(?:i18n(?:ext)?\.changeLanguage|setLocale)\s*\(|\blocale\.value\s*=")
TS_SUPPRESS_COMMENT_RE = re.compile(r"@ts-(?:ignore|nocheck)\b")
BARE_ESLINT_DISABLE_RE = re.compile(r"\beslint-disable(?:-next-line|-line)?(?=\s*(?:--|\*/|$))")
PR_GATE_ALLOW_DELETED_SE_RE = re.compile(r"\b(?:code-guard|pr-gate)-allow\s*:\s*deleted-side-effect\b", re.IGNORECASE)
COMPONENT_FN_HEADER_RE = re.compile(
    r"(?:"
    r"\bfunction\s+([A-Z][A-Za-z0-9_$]*)\s*(?:<[^>]*>)?\s*\("
    r"|\b(?:const|let|var)\s+([A-Z][A-Za-z0-9_$]*)\s*(?::[^=]+)?=\s*(?:(?:React\.)?(?:memo|forwardRef)\s*(?:<[^>]*>)?\s*\(\s*)*(?:async\s+)?(?:\(|[A-Za-z_$][\w$]*\s*=>|function\b)"
    r"|\brender[A-Z0-9_$]?\w*\s*\([^)]*\)\s*(?::[^{]+)?\{"
    r"|\bexport\s+default\s+function\s*\("
    r")"
)
LAZY_HELPER_HEADER_RE = re.compile(
    r"\b(?:function\s+lazyRetry|const\s+lazyRetry|let\s+lazyRetry)\b"
)

LAZY_CALL_RE = re.compile(
    r"(?:(?<![.\w$])(?:React\.)?lazy|(?<![.\w$])lazyRetry|\bdefineAsyncComponent|(?<![.\w$])dynamic)\s*\("
)
DEFINE_ASYNC_COMP_RE = re.compile(r"\bdefineAsyncComponent\s*\(")
PROMISE_ALL_SETTLED_RE = re.compile(r"\bPromise\s*\.\s*allSettled\s*\(")
PROMISE_COMBINATOR_RE = re.compile(r"\bPromise\s*\.\s*(?:all|race|any)\s*\(")
PROMISE_ANY_COMBINATOR_RE = re.compile(r"\bPromise\s*\.\s*(?:all|allSettled|race|any)\s*\(")
THEN_CALL_RE = re.compile(r"\.\s*then\s*\(")
NEW_PROMISE_CALL_RE = re.compile(r"\bnew\s+Promise\s*(?:<[^>]*>)?\s*\(")
ASYNC_PROMISE_EXEC_RE = re.compile(r"\bnew\s+Promise\s*(?:<[^>]*>)?\s*\(\s*async\b")
PROMISE_EXEC_RETURN_CALL_RE = re.compile(r"\breturn\s+(?:await\s+)?([A-Za-z_$][\w$.]*)\s*\(")
PROMISE_SAFE_RETURN_CALLEES = {"resolve", "reject", "clearTimeout", "clearInterval", "cancelAnimationFrame"}
FLOAT_DECIMAL_SCALE_RE = re.compile(
    r"(?:(?<![.\w$])(?:Number|parseFloat)\s*\([^()\n]+\)\s*(?:\*|\/)\s*(?:10\s*\*\*|Math\s*\.\s*pow\s*\(\s*10\b|1e(?:6|8|9|12|18)\b)"
    r"|(?:10\s*\*\*|Math\s*\.\s*pow\s*\(\s*10\b|1e(?:6|8|9|12|18)\b)[^;\n]*\*\s*(?:Number|parseFloat)\s*\()"
)


def _find_promise_executor_return_call(
    stripped_lines: Sequence[str],
    start_idx: int,
    start_col: int,
) -> Optional[Tuple[int, str]]:
    """Detect direct `return fn(...)` inside a `new Promise((resolve, reject) => { ... })` body.

    Skips nested inner function/arrow bodies and safe `return resolve(...)`/`return reject(...)` calls.
    """
    n_lines = len(stripped_lines)
    # Locate the executor's opening `{` within a short header window after `new Promise(`.
    exec_brace_pos: Optional[Tuple[int, int]] = None
    seen_arrow_or_fn = False
    for li in range(start_idx, min(n_lines, start_idx + 4)):
        line = stripped_lines[li]
        c0 = start_col if li == start_idx else 0
        sub = line[c0:]
        if "=>" in sub or re.search(r"\bfunction\b", sub):
            seen_arrow_or_fn = True
        b_idx = line.find("{", c0)
        if b_idx != -1 and seen_arrow_or_fn:
            exec_brace_pos = (li, b_idx)
            break
    if exec_brace_pos is None:
        return None

    # Walk executor body tracking brace depth and nested function depth.
    b_li, b_col = exec_brace_pos
    depth = 0
    nested_fn_depths: List[int] = []
    for li in range(b_li, min(n_lines, b_li + 80)):
        line = stripped_lines[li]
        c_start = b_col if li == b_li else 0
        i = c_start
        while i < len(line):
            ch = line[i]
            if ch == "{":
                depth += 1
                if depth > 1 and _is_fn_opening_brace(stripped_lines, li, i):
                    nested_fn_depths.append(depth)
            elif ch == "}":
                if nested_fn_depths and nested_fn_depths[-1] == depth:
                    nested_fn_depths.pop()
                depth -= 1
                if depth <= 0:
                    return None
            i += 1

        if depth >= 1 and not nested_fn_depths:
            scan_seg = line[b_col + 1:] if li == b_li else line
            m_ret = PROMISE_EXEC_RETURN_CALL_RE.search(scan_seg)
            if m_ret:
                callee = m_ret.group(1).split(".")[-1]
                if callee not in PROMISE_SAFE_RETURN_CALLEES:
                    return (li + 1, m_ret.group(1))
    return None


def _build_error_boundary_re(custom_components: Sequence[str] = ()) -> re.Pattern:
    """Merge built-in ErrorBoundary patterns with optional `.pr-gate/config.json` error_boundary_components."""
    if not custom_components:
        return ERROR_BOUNDARY_USAGE_RE
    extra_parts: List[str] = []
    for comp in custom_components:
        clean = str(comp).strip()
        if not clean or not re.match(r"^[A-Za-z_$][\w$.]*$", clean):
            continue
        esc = re.escape(clean)
        extra_parts.append(rf"<\s*{esc}\b")
        extra_parts.append(rf"\b(?:React\.)?createElement\s*\(\s*{esc}\b")
        extra_parts.append(rf"\bwith{esc}\s*\(")
        extra_parts.append(rf"[{{\s,](?:ErrorBoundary|errorElement)\s*:\s*[^,}}]*\b{esc}\b")
        extra_parts.append(rf"<Route\b[^>]*\b(?:ErrorBoundary|errorElement)\s*=\s*\{{?\s*{esc}\b")
        if "." not in clean:
            kebab = re.sub(r"(?<!^)(?=[A-Z])", "-", clean).lower()
            if kebab != clean.lower() and "-" in kebab:
                extra_parts.append(rf"<\s*{re.escape(kebab)}\b")
    if not extra_parts:
        return ERROR_BOUNDARY_USAGE_RE
    return re.compile(ERROR_BOUNDARY_USAGE_RE.pattern + "|" + "|".join(extra_parts))


# parse_diff_by_file is re-exported from _lib/diff_utils.py above.


def _social_meta_line_ranges(content: str) -> List[Tuple[int, int]]:
    """Return 1-based inclusive line ranges of social-preview <meta> tags (og:image / twitter:image)."""
    ranges: List[Tuple[int, int]] = []
    for m in SOCIAL_META_TAG_RE.finditer(content):
        start_ln = content.count("\n", 0, m.start()) + 1
        end_ln = content.count("\n", 0, m.end()) + 1
        ranges.append((start_ln, end_ln))
    return ranges


def _pkg_dir_for_file(rel_path: str, packages: Sequence[Dict[str, object]]) -> str:
    pkg_dir = _resolve_file_package_dir(rel_path, packages)
    if pkg_dir != ".":
        return pkg_dir
    norm = rel_path.replace("\\", "/").lstrip("./")
    m = re.match(r"^((?:apps|packages|web|libs)/[^/]+)/", norm)
    return m.group(1) if m else "."


def _shell_has_error_boundary(
    reader: RepoReader,
    cur_ref: Optional[str],
    repo: Path,
    pkg_rel_dir: str = ".",
    eb_re: re.Pattern = ERROR_BOUNDARY_USAGE_RE,
) -> bool:
    """Check if the owning package's app/layout/router shell has an ErrorBoundary (Monorepo & Mode B isolated)."""
    use_r = reader.audit_mode or (cur_ref is not None and cur_ref != "WORKTREE")
    prefix = "" if pkg_rel_dir in ("", ".") else pkg_rel_dir.strip("/") + "/"
    shell_globs = [
        "src/App.*",
        "src/app.*",
        "src/main.*",
        "src/index.*",
        "main.*",
        "index.*",
        "src/router.*",
        "src/routes.*",
        "src/router/*",
        "src/routes/*",
        "src/layouts/*",
        "src/layout/*",
        "app/layout.*",
        "app/error.*",
        "app/global-error.*",
    ]
    checked: Set[str] = set()
    if use_r:
        for pat in shell_globs:
            for rel in reader.glob_paths(prefix + pat, cur_ref):
                if Path(rel).suffix.lower() not in CODE_EXTS or rel in checked:
                    continue
                checked.add(rel)
                content = reader.read(cur_ref, rel) or ""
                if eb_re.search(strip_comments_and_strings(content)):
                    return True
        return False

    pkg_root = repo if pkg_rel_dir in ("", ".") else (repo / pkg_rel_dir)
    if not pkg_root.is_dir():
        return False
    for pat in shell_globs:
        for p in pkg_root.glob(pat):
            if not p.is_file() or p.suffix.lower() not in CODE_EXTS:
                continue
            rel = os.path.relpath(str(p), str(repo)).replace("\\", "/")
            if rel in checked:
                continue
            checked.add(rel)
            content = reader.read(cur_ref, rel) or ""
            if eb_re.search(strip_comments_and_strings(content)):
                return True
    return False


def _pkg_has_router_error_handler(
    reader: RepoReader,
    cur_ref: Optional[str],
    repo: Path,
    pkg_rel_dir: str = ".",
    eb_re: re.Pattern = ERROR_BOUNDARY_USAGE_RE,
    *,
    check_vue_on_error: bool = True,
) -> bool:
    """Check whether same sub-package router entrypoints define router.onError() or ErrorBoundary/errorElement."""
    use_r = reader.audit_mode or (cur_ref is not None and cur_ref != "WORKTREE")
    prefix = "" if pkg_rel_dir in ("", ".") else pkg_rel_dir.strip("/") + "/"
    router_entry_globs = [
        "src/router/index.*",
        "src/router.*",
        "src/routes/index.*",
        "src/routes.*",
        "router/index.*",
        "router.*",
        "routes/index.*",
        "routes.*",
    ]
    checked: Set[str] = set()

    def _iter_matches(globs: Sequence[str]) -> List[str]:
        rels: List[str] = []
        if use_r:
            for pat in globs:
                for rel in reader.glob_paths(prefix + pat, cur_ref):
                    if Path(rel).suffix.lower() in CODE_EXTS and rel not in checked:
                        rels.append(rel)
        else:
            pkg_root = repo if pkg_rel_dir in ("", ".") else (repo / pkg_rel_dir)
            if not pkg_root.is_dir():
                return []
            for pat in globs:
                for p in pkg_root.glob(pat):
                    if p.is_file() and p.suffix.lower() in CODE_EXTS:
                        rel = os.path.relpath(str(p), str(repo)).replace("\\", "/")
                        if rel not in checked:
                            rels.append(rel)
        return rels

    for rel in _iter_matches(router_entry_globs):
        checked.add(rel)
        raw = reader.read(cur_ref, rel) or ""
        stripped = strip_comments_and_strings(raw)
        if eb_re.search(stripped):
            return True
        if check_vue_on_error and VUE_ROUTER_ON_ERROR_RE.search(stripped):
            return True

    if check_vue_on_error:
        for rel in _iter_matches(("src/main.*", "main.*", "src/App.*", "src/app.*")):
            checked.add(rel)
            raw = reader.read(cur_ref, rel) or ""
            stripped = strip_comments_and_strings(raw)
            if eb_re.search(stripped) or MAIN_ROUTER_ON_ERROR_RE.search(stripped):
                return True
    return False


def _is_pure_route_table(rel_path: str, script_code: str) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("./")
    if re.search(r"(?:^|/)[^/]*layout[^/]*$", norm, re.IGNORECASE):
        return False
    name_ok = bool(
        re.search(r"(?:^|/)(?:router|routes)(?:/index)?\.(?:[cm]?[jt]sx?)$", norm, re.IGNORECASE)
        or re.search(r"(?:^|/)src/(?:router|routes)/.*\.(?:[cm]?[jt]sx?)$", norm, re.IGNORECASE)
    )
    if not name_ok:
        return False
    return "<Suspense" not in script_code


def _build_lazy_loader_call_re(lazy_helpers: Sequence[str] = ()) -> re.Pattern:
    clean = [h for h in lazy_helpers if re.match(r"^[A-Za-z_$][\w$]*$", h)]
    if not clean:
        return LAZY_CALL_RE
    extra = "|".join(rf"(?<![.\w$]){re.escape(h)}" for h in clean)
    return re.compile(
        r"(?:(?<![.\w$])(?:React\.)?lazy|(?<![.\w$])lazyRetry|\bdefineAsyncComponent|(?<![.\w$])dynamic|"
        + extra
        + r")\s*\("
    )


def _is_inside_lazy_loader_context(
    stripped_lines: Sequence[str],
    line_idx: int,
    col_start: int,
    lazy_loader_re: re.Pattern = LAZY_CALL_RE,
) -> bool:
    if _find_enclosing_call(stripped_lines, line_idx, col_start, lazy_loader_re, lookback=8) is not None:
        return True
    win_start = max(0, line_idx - 4)
    prefix = "\n".join(list(stripped_lines[win_start:line_idx]) + [stripped_lines[line_idx][:col_start]])
    if re.search(r"\b(?:component|loader|lazy)\s*:\s*(?:async\s*)?\([^)]*\)\s*=>\s*$", prefix):
        return True
    fn_hdr = _find_enclosing_function_header(stripped_lines, line_idx, col_start)
    if fn_hdr and re.search(
        r"(?:\b(?:component|loader|lazy)\s*:\s*(?:async\s*)?(?:\([^)]*\)\s*=>|function\b)|\b(?:async\s+)?(?:lazy|loader)\s*\([^)]*\)\s*\{)",
        fn_hdr,
    ):
        return True
    return False


def _has_sibling_next_error_file(reader: RepoReader, cur_ref: Optional[str], rel_path: str) -> bool:
    """Recursively look up ancestor Next.js App Router error.* / global-error.* boundaries under app/."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    parts = Path(norm).parts
    app_idx: Optional[int] = None
    for idx, seg in enumerate(parts[:-1]):
        if seg == "app":
            app_idx = idx
            break
    if app_idx is None:
        return False
    app_root_parts = parts[:app_idx + 1]
    dir_parts = list(parts[:-1])
    while len(dir_parts) >= len(app_root_parts):
        prefix = "/".join(dir_parts) + "/"
        names = ("error", "global-error") if len(dir_parts) == len(app_root_parts) else ("error",)
        for base_name in names:
            for ext in (".tsx", ".jsx", ".js", ".ts"):
                cand = f"{prefix}{base_name}{ext}"
                content = reader.read(cur_ref, cand)
                if content and content.strip():
                    return True
        dir_parts.pop()
    return False


def _asset_ref_regex(target: str) -> re.Pattern:
    return re.compile(
        rf"(?<![A-Za-z0-9_-]){re.escape(target)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9])",
        re.IGNORECASE,
    )


def _extract_assigned_timer_handle(
    stripped_lines: Sequence[str],
    line_idx: int,
    match_start: int,
) -> Tuple[Optional[str], bool]:
    """Return (handle_root, is_local_decl) for an assigned/returned setTimeout/setInterval call."""
    before = stripped_lines[line_idx][:match_start].strip()
    if not before:
        prev_idx = line_idx - 1
        while prev_idx >= 0 and not stripped_lines[prev_idx].strip():
            prev_idx -= 1
        before = stripped_lines[prev_idx].strip() if prev_idx >= 0 else ""

    if re.search(r"\breturn\s*$", before):
        return "__return__", False
    m_local = re.search(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*$", before)
    if m_local:
        return m_local.group(1), True
    m_member = re.search(r"\b(this\.[A-Za-z_$][\w$]*|[A-Za-z_$][\w$]*)(?:\.[A-Za-z_$][\w$]*)*\s*=\s*$", before)
    if m_member:
        return m_member.group(1), False
    return None, False


def _is_generic_lazy_wrapper_fn(
    stripped_lines: Sequence[str],
    line_idx: int,
    col_start: int,
    open_paren_col: int,
    fn_header: Optional[str],
) -> bool:
    """Return True if a React.lazy()/lazy() call lives inside a generic utility wrapper accepting a factory parameter."""
    window = "\n".join(stripped_lines[line_idx:min(len(stripped_lines), line_idx + 16)])
    arg_body = _extract_balanced_call_args(window, open_paren_col)
    if not arg_body:
        return False
    if re.search(r"(?<![.\w$])import\s*\(", arg_body):
        return False

    header_to_inspect: Optional[str] = None
    if fn_header is not None:
        if COMPONENT_FN_HEADER_RE.search(fn_header):
            return False
        fn_span = _find_enclosing_function_span(stripped_lines, line_idx, col_start)
        if fn_span is not None:
            body_text = _extract_span_text(stripped_lines, fn_span)
            if "<Suspense" in body_text or re.search(r"<\s*[A-Z][A-Za-z0-9_$]*\b", body_text):
                return False
        header_to_inspect = fn_header
    else:
        prefix_3l = "\n".join(
            list(stripped_lines[max(0, line_idx - 3):line_idx]) + [stripped_lines[line_idx][:col_start]]
        )
        m_expr = re.search(
            r"\b(?:const|let|var)\s+([a-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:<[^>]*>\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>\s*$",
            prefix_3l,
        )
        if not m_expr:
            return False
        header_to_inspect = m_expr.group(0)

    param_names = _extract_fn_param_names(header_to_inspect)
    if not param_names:
        return False
    return any(re.search(rf"\b{re.escape(pn)}\b", arg_body) for pn in param_names)


def _is_verified_react_lazy_match(
    stripped_lines: Sequence[str],
    line_idx: int,
    match_text: str,
    open_paren_col: int,
    react_lazy_idents: Set[str],
    lazy_helpers: Optional[Set[str]] = None,
) -> bool:
    """Verify a lazy() call truly belongs to React/code-splitting (never yup.lazy / valibot.lazy / custom lazy)."""
    ident = match_text.split("(")[0].strip()
    if ident in ("React.lazy", "lazyRetry") or ident in react_lazy_idents or (lazy_helpers and ident in lazy_helpers):
        return True
    if ident == "lazy":
        window = "\n".join(stripped_lines[line_idx:min(len(stripped_lines), line_idx + 16)])
        arg_body = _extract_balanced_call_args(window, open_paren_col)
        if arg_body and re.search(r"(?<![.\w$])import\s*\(", arg_body):
            if not re.search(r"\btypeof\s+import\s*\(|import\s*\([^)]*\)\s*\.(?!\s*(?:then|catch|finally)\b)[A-Za-z_$]", arg_body):
                return True
    return False


def _is_decl_not_call(line: str, match_start: int, match_end: int) -> bool:
    """Return True if an irreversible identifier followed by `(` is a declaration/method def, not a call."""
    prefix = line[:match_start]
    if re.search(r"\bfunction\s*\*?\s*$", prefix):
        return True
    if re.match(r"^\s*(?:import|export\s+type|interface|type)\b", line):
        return True
    if re.match(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:public\s+|private\s+|protected\s+)?(?:static\s+)?(?:readonly\s+)?(?:async\s+)?(?:get\s+|set\s+)?$",
        prefix,
    ):
        depth = 0
        j = match_end - 1
        while j < len(line):
            if line[j] == "(":
                depth += 1
            elif line[j] == ")":
                depth -= 1
                if depth == 0:
                    after_paren = line[j + 1:].strip()
                    if after_paren.startswith("{") or re.match(r"^:[^{;]*\{", after_paren):
                        return True
                    break
            j += 1
    return False


def _find_irreversible_calls_in_scope(
    stripped_lines: Sequence[str],
    line_idx: int,
    col_start: int,
    irreversible_re: re.Pattern,
    max_lines: int = 60,
) -> List[Tuple[str, int]]:
    """Return all (call_name, 1based_line) irreversible calls preceding (line_idx, col_start) in the same function scope."""
    start_line = max(0, line_idx - max_lines)
    start_col = 0
    brace_balance = 0
    closed_fn_ranges: List[Tuple[int, int]] = []
    closing_brace_line: Optional[int] = None

    for idx in range(line_idx, start_line - 1, -1):
        line = stripped_lines[idx]
        end_c = col_start if idx == line_idx else len(line)
        found_enclosing = False
        for c_idx in range(end_c - 1, -1, -1):
            ch = line[c_idx]
            if ch == "}":
                if brace_balance == 0:
                    closing_brace_line = idx
                brace_balance += 1
            elif ch == "{":
                if brace_balance > 0:
                    brace_balance -= 1
                    if brace_balance == 0 and closing_brace_line is not None:
                        if _is_fn_opening_brace(stripped_lines, idx, c_idx):
                            closed_fn_ranges.append((idx, closing_brace_line))
                        closing_brace_line = None
                    continue
                if _is_fn_opening_brace(stripped_lines, idx, c_idx):
                    start_line = idx
                    start_col = c_idx + 1
                    found_enclosing = True
                    break
        if found_enclosing:
            break

    hits: List[Tuple[str, int]] = []
    for idx in range(start_line, line_idx + 1):
        if any(lo <= idx <= hi for lo, hi in closed_fn_ranges):
            continue
        seg_start = start_col if idx == start_line else 0
        seg_end = col_start if idx == line_idx else len(stripped_lines[idx])
        if seg_start >= seg_end:
            continue
        seg = stripped_lines[idx][seg_start:seg_end]
        for m in irreversible_re.finditer(seg):
            abs_start = seg_start + m.start()
            abs_end = seg_start + m.end()
            if _is_decl_not_call(stripped_lines[idx], abs_start, abs_end):
                continue
            hits.append((m.group(1), idx + 1))
    return hits


def _find_irreversible_call_in_scope(
    stripped_lines: Sequence[str],
    line_idx: int,
    col_start: int,
    irreversible_re: re.Pattern,
    max_lines: int = 35,
) -> Optional[str]:
    """Search ONLY within the same enclosing function scope (preceding lines) for an irreversible call."""
    hits = _find_irreversible_calls_in_scope(stripped_lines, line_idx, col_start, irreversible_re, max_lines=max_lines)
    return hits[0][0] if hits else None


def _has_inline_allow_deleted_side_effect(raw_content: str) -> bool:
    """Return True iff `raw_content` contains an actual comment with `code-guard-allow: deleted-side-effect` (or legacy `pr-gate-allow:`)."""
    low = raw_content.lower() if raw_content else ""
    if not low or ("code-guard-allow" not in low and "pr-gate-allow" not in low):
        return False
    raw_lines = raw_content.splitlines()
    stripped_lines = strip_comments_only(raw_content).splitlines()
    for r_ln, s_ln in zip(raw_lines, stripped_lines):
        comment_only = _extract_comment_only_line(r_ln, s_ln)
        if comment_only and PR_GATE_ALLOW_DELETED_SE_RE.search(comment_only):
            return True
    return False


def _collect_added_reimport_targets(
    by_file: Dict[str, Dict[str, object]],
    reader: RepoReader,
    cur_ref: Optional[str],
    base_ref: Optional[str],
    aliases: Sequence[Tuple[str, str, str]],
) -> Tuple[Set[str], Set[str]]:
    """Collect newly added runtime static imports across non-test code files in this PR.

    Supports bare, named (`import { ... } from '...'`), default, and namespace imports,
    explicit `.ts`/`.tsx`/`.js`/`.jsx`/`.mjs`/`.cjs` suffixes, tsconfig `paths` aliases,
    and transitive local re-import closures up to depth 4.
    """
    direct_local_targets: List[str] = []
    added_raw_specs: Set[str] = set()

    for fname in by_file:
        if is_test_file(fname) or Path(fname).suffix.lower() not in CODE_EXTS:
            continue
        raw_cur = reader.read(cur_ref, fname)
        if not raw_cur:
            continue
        is_sfc = Path(fname).suffix.lower() in (".vue", ".svelte")
        script_cur = extract_sfc_scripts(raw_cur) if is_sfc else raw_cur
        cur_specs = extract_static_imports(script_cur)
        if not cur_specs:
            continue
        raw_base = reader.read(base_ref, fname) if base_ref else None
        if raw_base is not None:
            script_base = extract_sfc_scripts(raw_base) if is_sfc else raw_base
            base_specs = extract_static_imports(script_base)
            new_specs = cur_specs - base_specs
        else:
            new_specs = cur_specs

        for add_spec in new_specs:
            if not add_spec or STYLE_OR_TYPE_SPEC_RE.search(add_spec):
                continue
            added_raw_specs.add(add_spec)
            resolved_target = resolve_local_import(reader, cur_ref, fname, add_spec, aliases)
            if resolved_target:
                direct_local_targets.append(_strip_dot_slash(resolved_target))

    reimported_files = (
        collect_reachable_local_modules(direct_local_targets, reader, cur_ref, aliases, max_depth=4)
        if direct_local_targets
        else set()
    )
    return reimported_files, added_raw_specs


def _is_module_reimported_in_text(
    target_rel: str,
    orig_spec: str,
    all_added_combined: str,
    aliases: Sequence[Tuple[str, str, str]],
) -> bool:
    """Fallback re-import matcher on comment-stripped added text when full PR file map is unavailable."""
    if not all_added_combined:
        return False
    added_specs = extract_static_imports(all_added_combined)
    if not added_specs:
        return False
    if orig_spec in added_specs:
        return True
    norm_target = _strip_dot_slash(target_rel)
    stem = re.sub(r"(/index)?\.(?:[cm]?[jt]sx?|vue|svelte)$", "", norm_target)
    tail_stem = re.sub(r"^(?:apps|packages|web|libs)/[^/]+/", "", stem)
    tail_stem = re.sub(r"^src/", "", tail_stem)
    for sp in added_specs:
        sp_no_ext = re.sub(r"(/index)?\.(?:[cm]?[jt]sx?|vue|svelte)$", "", sp.strip())
        if sp_no_ext == orig_spec or sp_no_ext.endswith("/" + tail_stem) or sp_no_ext == tail_stem:
            return True
        alias_res = resolve_tsconfig_paths_alias(norm_target, sp, aliases)
        if alias_res:
            alias_stem = re.sub(r"(/index)?\.(?:[cm]?[jt]sx?|vue|svelte)$", "", alias_res)
            if alias_stem == stem or alias_stem == tail_stem:
                return True
    return False


def _check_single_file(
    rel_path: str,
    hunks: Dict[str, object],
    reader: RepoReader,
    base_ref: Optional[str],
    cur_ref: Optional[str],
    aliases: Sequence[Tuple[str, str, str]],
    shell_has_eb: bool,
    irreversible_re: Optional[re.Pattern],
    all_added_combined: str,
    mid_mode: bool = False,
    pkg_rel: str = ".",
    eb_re: re.Pattern = ERROR_BOUNDARY_USAGE_RE,
    vue_router_has_err: bool = False,
    react_router_entry_has_eb: bool = False,
    lazy_helpers: Sequence[str] = (),
    reimported_files: Optional[Set[str]] = None,
    added_raw_specs: Optional[Set[str]] = None,
    allow_deleted_side_effect: bool = False,
    g4_notes: Optional[List[str]] = None,
    *,
    generated_globs: Sequence[str] = (),
    max_single_file_lines: int = 800,
    forbidden_wire_methods: Sequence[Dict[str, str]] = (),
    safe_fetch_helpers: Sequence[str] = (),
    first_party_api_hosts: Sequence[str] = (),
    gate_allowlist: Optional[Dict[str, List[str]]] = None,
    is_frontend: bool = True,
    collected_exemptions: Optional[List[Dict[str, object]]] = None,
) -> Tuple[List[Dict[str, object]], List[Dict[str, object]], Set[Tuple[str, str, str]]]:
    errors: List[Dict[str, object]] = []
    warnings: List[Dict[str, object]] = []
    replaced_assets: Set[Tuple[str, str, str]] = set()

    ext = Path(rel_path).suffix.lower()
    is_test = is_test_file(rel_path)
    is_gen = is_generated_file(rel_path, generated_globs)
    added_tuples: List[Tuple[int, str]] = list(hunks["added"])  # type: ignore[arg-type]
    removed_lines: List[str] = list(hunks["removed"])  # type: ignore[arg-type]
    added_line_nums = {ln for ln, _ in added_tuples}
    added_text = "\n".join(l for _, l in added_tuples)

    raw_current = reader.read(cur_ref, rel_path) or ""
    raw_base = reader.read(base_ref, rel_path) if base_ref else None
    file_exemptions = (
        parse_inline_exemptions(rel_path, raw_current.splitlines(), added_line_nums)
        if (ext in CODE_EXTS and raw_current and added_line_nums)
        else []
    )
    if collected_exemptions is not None and file_exemptions:
        collected_exemptions.extend(file_exemptions)
    allow_map = gate_allowlist or {}

    # 2d. G9: Suppression comments (@ts-ignore / @ts-nocheck / bare eslint-disable without rule name)
    # Explicitly skip generated files (e.g. OpenAPI `.generated.ts` headers carrying `// @ts-nocheck`)
    if ext in CODE_EXTS and raw_current and added_line_nums and not is_gen:
        raw_lines_all = raw_current.splitlines()
        comment_stripped_all_lines = strip_comments_only(raw_current).splitlines()
        suppression_spots: List[Dict[str, object]] = []
        for ln in sorted(added_line_nums):
            if not (1 <= ln <= len(raw_lines_all) and ln <= len(comment_stripped_all_lines)):
                continue
            comment_only = _extract_comment_only_line(raw_lines_all[ln - 1], comment_stripped_all_lines[ln - 1])
            if not comment_only.strip():
                continue
            if TS_SUPPRESS_COMMENT_RE.search(comment_only) or BARE_ESLINT_DISABLE_RE.search(comment_only):
                suppression_spots.append({
                    "line": ln,
                    "code": raw_lines_all[ln - 1].strip()[:100],
                })
        if suppression_spots:
            warnings.append({
                "gate": "G9_SUPPRESSION_COMMENT",
                "file": rel_path,
                "line": suppression_spots[0]["line"],
                "message": (
                    f"Added {len(suppression_spots)} type/lint suppression comment(s) "
                    "(@ts-ignore/@ts-nocheck/bare eslint-disable); fix root cause or specify a targeted rule instead."
                ),
                "samples": suppression_spots[:3],
            })

    if ext in CODE_EXTS and not is_test and raw_current:
        is_sfc = ext in (".vue", ".svelte")
        script_current = extract_sfc_scripts(raw_current) if is_sfc else raw_current
        script_base = extract_sfc_scripts(raw_base) if (raw_base and is_sfc) else raw_base
        script_lines = script_current.splitlines()
        stripped_script = strip_comments_and_strings(script_current)
        stripped_lines = stripped_script.splitlines()
        comment_only_script = strip_comments_only(script_current)
        stripped_raw = strip_comments_and_strings(raw_current)

        script_added_nums = {
            ln for ln in added_line_nums
            if 1 <= ln <= len(script_lines) and script_lines[ln - 1].strip() != ""
        } if is_sfc else added_line_nums
        stripped_added_text = "\n".join(
            stripped_lines[ln - 1] for ln in sorted(script_added_nums) if 1 <= ln <= len(stripped_lines)
        )

        # 2a. Brace-aware deep control-flow nesting (> 3) + true try/catch & catch-block line maps
        deep, in_try_catch_lines, inside_any_try_lines, in_catch_lines = analyze_script_blocks(
            script_current, script_added_nums, max_depth=3
        )
        if deep:
            warnings.append({
                "gate": "G2_NESTING_DEPTH",
                "file": rel_path,
                "message": f"Added control-flow exceeds nesting depth 3 ({len(deep)} spot(s)); flatten with early returns/helpers.",
                "samples": deep[:3],
            })

        # 2b. Long newly added function hint (unified across --mid and post modes)
        long_fns = check_long_added_functions(script_current, script_added_nums, limit=50)
        if long_fns:
            warnings.append({
                "gate": "G2_LONG_FUNCTION",
                "file": rel_path,
                "message": f"Added function exceeds 50 lines ({long_fns[0]['name']}: {long_fns[0]['length']}L); consider splitting pure logic/hooks/view.",
                "samples": long_fns[:2],
            })

        # 2c. console.log left in added non-comment lines
        for ln in sorted(script_added_nums):
            if 1 <= ln <= len(stripped_lines) and re.search(r"\bconsole\.log\s*\(", stripped_lines[ln - 1]):
                warnings.append({
                    "gate": "G2_CONSOLE_LOG",
                    "file": rel_path,
                    "line": ln,
                    "message": "Added console.log statement; remove debug logging before PR.",
                })

        # 3a. Lazy component without ErrorBoundary
        lazy_helper_set: Set[str] = {h for h in lazy_helpers if re.match(r"^[A-Za-z_$][\w$]*$", h)}
        lazy_loader_call_re = _build_lazy_loader_call_re(sorted(lazy_helper_set))
        all_helper_names = sorted({"lazyRetry"} | lazy_helper_set)
        helper_header_re = re.compile(
            r"\b(?:function|const|let|var)\s+(?:" + "|".join(re.escape(h) for h in all_helper_names) + r")\b"
        )
        helper_fn_decl_re = re.compile(
            r"\bfunction\s+(?:" + "|".join(re.escape(h) for h in all_helper_names) + r")\s*(?:<[^>]*>)?\s*\("
        )

        react_lazy_idents = extract_react_lazy_idents(comment_only_script)
        extra_lazy_idents = sorted((i for i in (react_lazy_idents | lazy_helper_set) if i not in ("lazy", "lazyRetry")))
        if extra_lazy_idents:
            lazy_call_re = re.compile(
                REACT_LAZY_CALL_RE.pattern
                + "|"
                + "|".join(rf"(?<![.\w$]){re.escape(ident)}\s*\(" for ident in extra_lazy_idents)
            )
        else:
            lazy_call_re = REACT_LAZY_CALL_RE

        has_added_react_lazy = False
        inline_lazy_spot: Optional[Tuple[int, str]] = None
        for ln in sorted(script_added_nums):
            if not (1 <= ln <= len(stripped_lines)):
                continue
            s_line = stripped_lines[ln - 1]
            if helper_fn_decl_re.search(s_line):
                continue
            for m_lz in lazy_call_re.finditer(s_line):
                col = m_lz.start()
                open_paren_col = m_lz.end() - 1
                if not _is_verified_react_lazy_match(
                    stripped_lines, ln - 1, m_lz.group(0), open_paren_col, react_lazy_idents, lazy_helpers=lazy_helper_set
                ):
                    continue
                if _find_enclosing_call(stripped_lines, ln - 1, col, USE_MEMO_CALL_RE, lookback=8) is not None:
                    inline_lazy_spot = (
                        ln,
                        f"Added useMemo(() => lazy(...)) at L{ln}; creating lazy() inside useMemo triggers remount/retry storms — hoist lazy() to module scope.",
                    )
                    break
                fn_header = _find_enclosing_function_header(stripped_lines, ln - 1, col)
                if fn_header and helper_header_re.search(fn_header):
                    continue
                if _is_generic_lazy_wrapper_fn(stripped_lines, ln - 1, col, open_paren_col, fn_header):
                    continue
                if fn_header and COMPONENT_FN_HEADER_RE.search(fn_header):
                    inline_lazy_spot = (
                        ln,
                        f"Added lazy()/React.lazy() inside component/render body at L{ln}; calling lazy() during render recreates the component type and causes remount/retry storms — hoist to module scope.",
                    )
                    break
                has_added_react_lazy = True
            if inline_lazy_spot is not None:
                break

        has_local_eb = bool(eb_re.search(stripped_raw))
        if inline_lazy_spot is not None:
            errors.append({
                "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                "file": rel_path,
                "line": inline_lazy_spot[0],
                "message": inline_lazy_spot[1],
            })
        elif has_added_react_lazy:
            is_exempt_route_table = _is_pure_route_table(rel_path, stripped_script) and shell_has_eb
            if not has_local_eb and not is_exempt_route_table:
                errors.append({
                    "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                    "file": rel_path,
                    "message": "Added lazy()/lazyRetry() component without a rendered local ErrorBoundary (unused imports excluded; risk: chunk load failure white-screen or non-core widget crashing parent page).",
                })

        # Next.js dynamic() imported from 'next/dynamic'
        m_next_dyn = re.search(
            r"""import\s+([A-Za-z_$][\w$]*)\s+from\s+['"]next/dynamic['"]""",
            comment_only_script,
        )
        if m_next_dyn:
            dyn_ident = m_next_dyn.group(1)
            if re.search(rf"(?<![.\w$]){re.escape(dyn_ident)}\s*\(", stripped_added_text):
                has_next_error = _has_sibling_next_error_file(reader, cur_ref, rel_path)
                if not has_local_eb and not has_next_error:
                    errors.append({
                        "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                        "file": rel_path,
                        "message": f"Added Next.js {dyn_ident}() component without local ErrorBoundary or sibling route error.tsx fallback.",
                    })

        # Vue defineAsyncComponent()
        if re.search(r"\bdefineAsyncComponent\s*\(", stripped_added_text):
            has_on_error_captured = bool(re.search(r"\bonErrorCaptured\b", stripped_script))
            for ln in sorted(script_added_nums):
                if 1 <= ln <= len(stripped_lines) and re.search(r"\bdefineAsyncComponent\s*\(", stripped_lines[ln - 1]):
                    win = "\n".join(stripped_lines[ln - 1:min(len(stripped_lines), ln + 15)])
                    if not re.search(r"\berrorComponent\b", win) and not has_on_error_captured and not has_local_eb:
                        errors.append({
                            "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                            "file": rel_path,
                            "line": ln,
                            "message": "Added Vue defineAsyncComponent() without errorComponent or onErrorCaptured fallback (comment-stripped check).",
                        })
                        break

        # Vue/Generic lazy component (`component: () => import(...)`), `loader: () => import(...)`,
        # and React Router v6.4+ (`lazy: () => import(...)`)
        is_vue_router_ctx = bool(
            ROUTER_PATH_RE.search(rel_path)
            or re.search(r"\b(?:createRouter|VueRouter)\b", stripped_script)
            or re.search(r"""['"]vue-router['"]""", comment_only_script)
        )
        has_local_vue_on_error = bool(VUE_ROUTER_ON_ERROR_RE.search(stripped_script))
        is_react_router_root = bool(REACT_ROUTER_ROOT_RE.search(stripped_script))
        route_lazy_reported = False
        for ln in sorted(script_added_nums):
            if route_lazy_reported or not (1 <= ln <= len(stripped_lines)):
                continue
            s_line = stripped_lines[ln - 1]
            for m_imp in re.finditer(r"(?<![.\w$])import\s*\(", s_line):
                col = m_imp.start()
                if _is_ts_type_import_at(stripped_lines, ln - 1, col):
                    continue
                win_start = max(0, ln - 4)
                prefix_win = "\n".join(list(stripped_lines[win_start:ln - 1]) + [s_line[:col]])
                fn_hdr = _find_enclosing_function_header(stripped_lines, ln - 1, col)

                is_component_lazy = (
                    bool(re.search(r"\bcomponent\s*:\s*(?:async\s*)?\([^)]*\)\s*=>\s*(?:\{\s*return\s+)?$", prefix_win))
                    or bool(fn_hdr and re.search(r"\bcomponent\s*:\s*(?:async\s*)?(?:\([^)]*\)\s*=>|function\b)", fn_hdr))
                )
                is_loader_lazy = (
                    (
                        bool(re.search(r"\bloader\s*:\s*(?:async\s*)?\([^)]*\)\s*=>\s*(?:\{\s*return\s+)?$", prefix_win))
                        or bool(
                            fn_hdr
                            and re.search(
                                r"(?:\bloader\s*:\s*(?:async\s*)?(?:\([^)]*\)\s*=>|function\b)|\b(?:async\s+)?loader\s*\([^)]*\)\s*\{)",
                                fn_hdr,
                            )
                        )
                    )
                    and _find_enclosing_call(stripped_lines, ln - 1, col, DEFINE_ASYNC_COMP_RE, lookback=12) is None
                )
                is_react_route_lazy = (
                    bool(re.search(r"\blazy\s*:\s*(?:async\s*)?\([^)]*\)\s*=>\s*(?:\{\s*return\s+)?$", prefix_win))
                    or bool(
                        fn_hdr
                        and re.search(
                            r"(?:\blazy\s*:\s*(?:async\s*)?(?:\([^)]*\)\s*=>|function\b)|\b(?:async\s+)?lazy\s*\([^)]*\)\s*\{)",
                            fn_hdr,
                        )
                    )
                )
                if not is_component_lazy and not is_loader_lazy and not is_react_route_lazy:
                    continue

                stmt = _extract_stmt_from(stripped_lines, ln - 1, col)
                if has_outer_promise_catch(stmt):
                    continue
                if (
                    re.search(r"\bawait\s*$", prefix_win)
                    and (ln in in_try_catch_lines)
                    and not _is_inside_nested_fn_in_try(stripped_lines, ln - 1, col)
                ):
                    continue

                if is_component_lazy:
                    if is_vue_router_ctx:
                        if not (has_local_vue_on_error or has_local_eb or vue_router_has_err):
                            errors.append({
                                "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                                "file": rel_path,
                                "line": ln,
                                "message": (
                                    f"Added Vue Router lazy route (component: () => import()) at L{ln} without "
                                    "router.onError(), .catch(), or ErrorBoundary/onErrorCaptured fallback."
                                ),
                            })
                            route_lazy_reported = True
                            break
                    else:
                        if not has_local_eb:
                            errors.append({
                                "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                                "file": rel_path,
                                "line": ln,
                                "message": (
                                    f"Added lazy component loader (component: () => import()) at L{ln} without "
                                    ".catch(), try/catch, or local ErrorBoundary/onErrorCaptured fallback."
                                ),
                            })
                            route_lazy_reported = True
                            break
                elif is_loader_lazy:
                    covered_by_router = bool(
                        ROUTER_PATH_RE.search(rel_path)
                        and (
                            ((not is_react_router_root) and react_router_entry_has_eb)
                            or (is_vue_router_ctx and (has_local_vue_on_error or vue_router_has_err))
                        )
                    )
                    if not (has_local_eb or covered_by_router):
                        errors.append({
                            "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                            "file": rel_path,
                            "line": ln,
                            "message": (
                                f"Added lazy loader (loader: () => import()) at L{ln} without "
                                ".catch(), try/catch, errorElement, or ErrorBoundary fallback."
                            ),
                        })
                        route_lazy_reported = True
                        break
                elif is_react_route_lazy:
                    covered_by_entry = (not is_react_router_root) and react_router_entry_has_eb
                    if not (has_local_eb or covered_by_entry):
                        errors.append({
                            "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                            "file": rel_path,
                            "line": ln,
                            "message": (
                                f"Added React Router lazy route (lazy: () => import()) at L{ln} without "
                                "errorElement, ErrorBoundary, or configured error_boundary_components fallback."
                            ),
                        })
                        route_lazy_reported = True
                        break

        # 3b. Callsite-scoped dynamic import() without depth-0 `.catch()` or enclosing try/catch
        dyn_reported = False
        for ln in sorted(script_added_nums):
            if dyn_reported or not (1 <= ln <= len(stripped_lines)):
                continue
            s_line = stripped_lines[ln - 1]
            for m_imp in re.finditer(r"(?<![.\w$])import\s*\(", s_line):
                col = m_imp.start()
                if _is_ts_type_import_at(stripped_lines, ln - 1, col):
                    continue
                if _is_inside_lazy_loader_context(stripped_lines, ln - 1, col, lazy_loader_re=lazy_loader_call_re):
                    continue
                stmt = _extract_stmt_from(stripped_lines, ln - 1, col)
                if has_outer_promise_catch(stmt):
                    continue
                if _find_enclosing_call(stripped_lines, ln - 1, col, PROMISE_ALL_SETTLED_RE, lookback=10) is not None:
                    continue
                comb = _find_enclosing_call(stripped_lines, ln - 1, col, PROMISE_COMBINATOR_RE, lookback=10)
                if comb is not None:
                    c_ln, c_col = comb
                    outer_stmt = _extract_stmt_from(stripped_lines, c_ln, c_col)
                    if has_outer_promise_catch(outer_stmt):
                        continue
                    c_prefix = "\n".join(
                        list(stripped_lines[max(0, c_ln - 2):c_ln]) + [stripped_lines[c_ln][:c_col]]
                    )
                    if (
                        re.search(r"\bawait\s*$", c_prefix)
                        and ((c_ln + 1) in in_try_catch_lines)
                        and not _is_inside_nested_fn_in_try(stripped_lines, c_ln, c_col)
                    ):
                        continue
                prefix_3l = "\n".join(
                    list(stripped_lines[max(0, ln - 3):ln - 1]) + [s_line[:col]]
                )
                is_event_handler = bool(
                    re.search(
                        r"(?:\bon[A-Z]\w*\s*=|\.\s*on(?:click|dblclick|mousedown|mouseup|mouseenter|mouseleave|mouseover|mousemove|keydown|keyup|keypress|focus|blur|change|input|submit|load|error|scroll|resize|touchstart|touchend|pointerdown|pointerup)\s*=|(?:@|v-on:)[a-zA-Z][\w.:-]*\s*=|\baddEventListener\s*\()",
                        prefix_3l,
                    )
                )
                inside_async_scheduler = (
                    _find_enclosing_call(stripped_lines, ln - 1, col, ASYNC_CALLBACK_SCHEDULER_RE, lookback=12) is not None
                )
                has_unhandled_then = has_outer_promise_then(stmt)

                inside_unhandled_then = False
                enc_then = _find_enclosing_call(stripped_lines, ln - 1, col, THEN_CALL_RE, lookback=8)
                if enc_then is not None:
                    t_ln, t_col = enc_then
                    outer_then_stmt = _extract_stmt_from(stripped_lines, t_ln, t_col)
                    if has_outer_promise_catch(outer_then_stmt):
                        continue
                    t_prefix = "\n".join(
                        list(stripped_lines[max(0, t_ln - 3):t_ln]) + [stripped_lines[t_ln][:t_col]]
                    )
                    if (
                        re.search(r"\bawait\b", t_prefix)
                        and ((t_ln + 1) in in_try_catch_lines)
                        and not _is_inside_nested_fn_in_try(stripped_lines, t_ln, t_col)
                    ):
                        continue
                    inside_unhandled_then = True

                in_same_fn_try = (
                    (ln in in_try_catch_lines)
                    and not _is_inside_nested_fn_in_try(stripped_lines, ln - 1, col)
                    and not re.search(r"=>\s*await\s*$", prefix_3l)
                )
                in_any_try = ln in inside_any_try_lines
                if re.search(r"\bawait\s*$", prefix_3l) and in_same_fn_try:
                    continue
                if (
                    re.search(r"\breturn\s*$", prefix_3l)
                    and not is_event_handler
                    and not has_unhandled_then
                    and not inside_unhandled_then
                    and not inside_async_scheduler
                    and not in_any_try
                ):
                    continue
                if (
                    re.search(r"=>\s*$", prefix_3l)
                    and not is_event_handler
                    and not has_unhandled_then
                    and not inside_unhandled_then
                    and not inside_async_scheduler
                    and not in_any_try
                ):
                    continue

                errors.append({
                    "gate": "G3_DYNAMIC_IMPORT_NO_CATCH",
                    "file": rel_path,
                    "line": ln,
                    "message": f"Added dynamic import() at L{ln} without outer .catch() or enclosing try/catch fallback.",
                })
                dyn_reported = True
                break

        # 3c. Irreversible side-effect call BEFORE await import() or Promise.all([import(...)]) (G6)
        if (
            irreversible_re is not None
            and "import" in stripped_script
            and irreversible_re.search(stripped_script)
        ):
            g6_reported = False
            for idx_ln, s_line in enumerate(stripped_lines):
                if g6_reported:
                    break
                ln = idx_ln + 1
                for m_imp in re.finditer(r"(?<![.\w$])import\s*\(", s_line):
                    col = m_imp.start()
                    if _is_ts_type_import_at(stripped_lines, idx_ln, col):
                        continue
                    if _is_inside_lazy_loader_context(stripped_lines, idx_ln, col, lazy_loader_re=lazy_loader_call_re):
                        continue
                    prev_ln_text = stripped_lines[idx_ln - 1] if idx_ln > 0 else ""
                    prefix_2l = f"{prev_ln_text}\n{s_line[:col]}"
                    is_awaited_import = bool(re.search(r"\bawait\s*$", prefix_2l))
                    comb_pos = _find_enclosing_call(stripped_lines, idx_ln, col, PROMISE_ANY_COMBINATOR_RE, lookback=12)
                    if not is_awaited_import and comb_pos is None:
                        continue

                    import_touched = (ln in script_added_nums) or (
                        comb_pos is not None and (comb_pos[0] + 1) in script_added_nums
                    )
                    irrev_hits = _find_irreversible_calls_in_scope(
                        stripped_lines, idx_ln, col, irreversible_re, max_lines=60
                    )
                    if not irrev_hits:
                        continue
                    if import_touched:
                        irrev_name, irrev_ln = irrev_hits[-1]
                    else:
                        added_irrev = [(nm, h_ln) for nm, h_ln in irrev_hits if h_ln in script_added_nums]
                        if not added_irrev:
                            continue
                        irrev_name, irrev_ln = added_irrev[-1]

                    import_kind = "Promise combinator import()" if (comb_pos is not None and not is_awaited_import) else "await import()"
                    errors.append({
                        "gate": "G6_LAZY_IMPORT_AFTER_SIDE_EFFECT",
                        "file": rel_path,
                        "line": ln if import_touched else irrev_ln,
                        "message": (
                            f"Dynamic {import_kind} at L{ln} appears after irreversible call '{irrev_name}()' (L{irrev_ln}); "
                            "preload lazy module BEFORE irreversible actions."
                        ),
                    })
                    g6_reported = True
                    break

        # 3d. i18n locale fallback inside any catch block without monotonic sequence guard (G7)
        g7_reported = False
        has_i18n_seq_guard = bool(
            re.search(r"(languageRequest|requestId|requestSeq|requestBefore|latestReq|seq\s*!==|token\s*!==)", stripped_script)
        )
        if not has_i18n_seq_guard:
            for ln in sorted(script_added_nums):
                if g7_reported or not (1 <= ln <= len(stripped_lines)):
                    continue
                for m_i18n in I18N_SWITCH_RE.finditer(stripped_lines[ln - 1]):
                    inside_catch = (ln in in_catch_lines) or (
                        _find_enclosing_call(stripped_lines, ln - 1, m_i18n.start(), CATCH_CALL_RE, lookback=12)
                        is not None
                    )
                    if inside_catch:
                        warnings.append({
                            "gate": "G7_I18N_FALLBACK_RACE",
                            "file": rel_path,
                            "line": ln,
                            "message": f"Calls locale fallback at L{ln} inside error/catch path without a monotonic request sequence guard (risk: stale fallback overwriting newer locale switch).",
                        })
                        g7_reported = True
                        break

        # 3e. setTimeout & setInterval without function/effect-scoped clearTimeout/clearInterval or lifecycle cleanup
        for timer_fn, clear_fn in (("setTimeout", "clearTimeout"), ("setInterval", "clearInterval")):
            timer_re = re.compile(rf"(?<![.\w$])(?:(?:window|globalThis|self)\s*\.\s*)?{timer_fn}\s*\(")
            added_timer_lines = [
                ln for ln in sorted(script_added_nums)
                if 1 <= ln <= len(stripped_lines) and timer_re.search(stripped_lines[ln - 1])
            ]
            if not added_timer_lines:
                continue

            non_exempt_lines: List[int] = []
            for ln in added_timer_lines:
                if timer_fn == "setTimeout":
                    win_3l = "\n".join(stripped_lines[max(0, ln - 2):min(len(stripped_lines), ln + 1)])
                    if PROMISE_SLEEP_RE.search(win_3l):
                        continue
                non_exempt_lines.append(ln)

            if not non_exempt_lines:
                continue

            has_file_clear = clear_fn in stripped_script
            has_abort_cleanup = bool(
                re.search(r"\b(?:AbortSignal|AbortController)\b|\bsignal\s*\??\.\s*addEventListener\b", stripped_script)
            ) and has_file_clear
            vue_needs_unmount = (
                ext == ".vue"
                and "<script setup" in raw_current.lower()
                and not has_abort_cleanup
                and not re.search(
                    r"\b(?:onUnmounted|onBeforeUnmount|onScopeDispose|onCleanup|onWatcherCleanup)\b",
                    stripped_script,
                )
            )
            svelte_needs_destroy = (
                ext == ".svelte"
                and not has_abort_cleanup
                and not re.search(r"(?:\bonDestroy\b|(?<![.\w$])\$effect\b)", stripped_script)
            )

            unstored_timer_line: Optional[int] = None
            uncleaned_scope_line: Optional[int] = None
            for ln in non_exempt_lines:
                for m_tm in timer_re.finditer(stripped_lines[ln - 1]):
                    col = m_tm.start()
                    line_before_call = stripped_lines[ln - 1][:col].strip()
                    is_unstored = False
                    if not line_before_call:
                        prev_idx = ln - 2
                        while prev_idx >= 0 and not stripped_lines[prev_idx].strip():
                            prev_idx -= 1
                        prev_tail = stripped_lines[prev_idx].strip() if prev_idx >= 0 else ""
                        if not (prev_tail.endswith(("=", "=>", "(", ",", "?", ":")) or re.search(r"\breturn$", prev_tail)):
                            is_unstored = True
                    elif (
                        line_before_call.endswith("{")
                        or line_before_call.endswith(";")
                        or re.search(r"(?:\bif\s*\([^)]*\)|\belse|\bvoid)\s*$", line_before_call)
                    ):
                        is_unstored = True
                    if is_unstored:
                        unstored_timer_line = ln
                        break

                    fn_span = _find_enclosing_function_span(stripped_lines, ln - 1, col)
                    if fn_span is None:
                        if not has_file_clear:
                            uncleaned_scope_line = ln
                            break
                        continue

                    scope_text = _extract_span_text(stripped_lines, fn_span)
                    if clear_fn in scope_text:
                        continue

                    handle_root, is_local_decl = _extract_assigned_timer_handle(stripped_lines, ln - 1, col)
                    if handle_root == "__return__":
                        fn_hdr_before = "\n".join(stripped_lines[max(0, fn_span[0] - 2):fn_span[0] + 1])
                        if not re.search(r"\b(?:useEffect|useLayoutEffect)\s*\(", fn_hdr_before):
                            continue
                    elif handle_root and not is_local_decl:
                        parent_span = _find_enclosing_function_span(stripped_lines, fn_span[0], fn_span[1])
                        parent_text = _extract_span_text(stripped_lines, parent_span) if parent_span else stripped_script
                        if re.search(rf"\b{clear_fn}\s*\([^)]*\b{re.escape(handle_root)}\b", parent_text):
                            continue
                    uncleaned_scope_line = ln
                    break
                if unstored_timer_line is not None or uncleaned_scope_line is not None:
                    break

            if vue_needs_unmount or svelte_needs_destroy or unstored_timer_line is not None or uncleaned_scope_line is not None:
                if vue_needs_unmount:
                    detail = f"missing onUnmounted/onCleanup/{clear_fn} cleanup in Vue <script setup>"
                elif svelte_needs_destroy:
                    detail = f"missing onDestroy/$effect/{clear_fn} cleanup in Svelte component"
                elif unstored_timer_line is not None:
                    detail = f"bare unstored {timer_fn}() at L{unstored_timer_line} cannot be cleared"
                else:
                    detail = f"missing {clear_fn}() cleanup in enclosing function/effect scope at L{uncleaned_scope_line}"
                warnings.append({
                    "gate": "G3_SETTIMEOUT_NO_CLEANUP",
                    "file": rel_path,
                    "line": unstored_timer_line or uncleaned_scope_line or non_exempt_lines[0],
                    "message": f"Added {timer_fn}() ({detail}; risk: rapid re-click race, interval leak, or post-unmount state update).",
                })

        # 3f. G10: async Promise executor or returning a call inside new Promise(...) executor
        g10_reported = False
        for ln in sorted(script_added_nums):
            if g10_reported or not (1 <= ln <= len(stripped_lines)):
                continue
            s_line = stripped_lines[ln - 1]
            if ASYNC_PROMISE_EXEC_RE.search(s_line):
                errors.append({
                    "gate": "G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR",
                    "file": rel_path,
                    "line": ln,
                    "message": f"Added async Promise executor at L{ln}; rejected errors inside `new Promise(async ...)` are silently dropped — use an async function instead.",
                })
                g10_reported = True
                break
            for m_np in NEW_PROMISE_CALL_RE.finditer(s_line):
                ret_hit = _find_promise_executor_return_call(stripped_lines, ln - 1, m_np.start())
                if ret_hit is not None:
                    ret_ln, callee = ret_hit
                    errors.append({
                        "gate": "G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR",
                        "file": rel_path,
                        "line": ret_ln,
                        "message": f"Promise executor at L{ln} returns `{callee}(...)` at L{ret_ln} instead of calling resolve/reject; `new Promise` ignores executor return values and hangs callers forever.",
                    })
                    g10_reported = True
                    break

        # 3g. G11: Float scaling of decimal strings via Number()/parseFloat() * 10**decimals
        for ln in sorted(script_added_nums):
            if not (1 <= ln <= len(stripped_lines)):
                continue
            if FLOAT_DECIMAL_SCALE_RE.search(stripped_lines[ln - 1]):
                warnings.append({
                    "gate": "G11_FLOAT_DECIMAL_SCALING",
                    "file": rel_path,
                    "line": ln,
                    "message": f"Float decimal scaling via Number()/parseFloat() * 10**N at L{ln} drops precision beyond 2^53-1; parse string digits and scale with BigInt.",
                })
                break

        # 4. Deleted static imports -> scan transitive top-level side effects + full re-import exemption + escape hatches
        if script_base is not None and base_ref:
            base_specs = extract_static_imports(script_base)
            cur_specs = extract_static_imports(script_current)
            removed_specs = sorted(base_specs - cur_specs)
            removed_bare_specs = extract_bare_imports(script_base) - extract_bare_imports(script_current)
            inline_g4_allowed = _has_inline_allow_deleted_side_effect(raw_current)
            g4_exempt_reason = (
                "--allow-deleted-side-effect"
                if allow_deleted_side_effect
                else ("inline 'code-guard-allow: deleted-side-effect'" if inline_g4_allowed else "")
            )

            eff_reimported: Optional[Set[str]] = None
            eff_raw_specs: Set[str] = set(added_raw_specs or ())
            if removed_specs:
                if reimported_files is not None:
                    cur_local_targets = [
                        _strip_dot_slash(rt)
                        for cs in cur_specs
                        if cs and not STYLE_OR_TYPE_SPEC_RE.search(cs)
                        for rt in (resolve_local_import(reader, cur_ref, rel_path, cs, aliases),)
                        if rt
                    ]
                    still_imported_locally = (
                        collect_reachable_local_modules(cur_local_targets, reader, cur_ref, aliases, max_depth=4)
                        if cur_local_targets
                        else set()
                    )
                    eff_reimported = reimported_files | still_imported_locally
                elif all_added_combined:
                    eff_raw_specs.update(extract_static_imports(all_added_combined))

            reported_se_pairs: Set[Tuple[str, str, Tuple[str, ...]]] = set()
            for spec in removed_specs:
                resolved = resolve_local_import(reader, base_ref, rel_path, spec, aliases)
                if not resolved:
                    if (
                        spec in removed_bare_specs
                        and not STYLE_OR_TYPE_SPEC_RE.search(spec)
                        and spec not in eff_raw_specs
                        and not re.search(rf"""(?:^|[\n;])\s*import\s+['"]{re.escape(spec)}['"]""", all_added_combined)
                    ):
                        if g4_exempt_reason:
                            if g4_notes is not None:
                                g4_notes.append(f"G4 suppressed in {rel_path} for '{spec}' via {g4_exempt_reason}.")
                        else:
                            warnings.append({
                                "gate": "G4_DELETED_BARE_IMPORT_SIDE_EFFECT",
                                "file": rel_path,
                                "removed_import": spec,
                                "message": f"Removed bare side-effect import '{spec}'; verify global initialization/locale/polyfill registration still executes on boot.",
                            })
                    continue

                norm_resolved = _strip_dot_slash(resolved)
                se_hits = scan_transitive_side_effects(reader, base_ref, resolved, aliases, max_depth=4)
                if not se_hits:
                    if spec in removed_bare_specs and not STYLE_OR_TYPE_SPEC_RE.search(spec):
                        reimported_local = (
                            (eff_reimported is not None and norm_resolved in eff_reimported)
                            or spec in eff_raw_specs
                            or _is_module_reimported_in_text(norm_resolved, spec, all_added_combined, aliases)
                        )
                        if not reimported_local:
                            if g4_exempt_reason:
                                if g4_notes is not None:
                                    g4_notes.append(f"G4 suppressed in {rel_path} for '{spec}' ({resolved}) via {g4_exempt_reason}.")
                            else:
                                warnings.append({
                                    "gate": "G4_DELETED_BARE_IMPORT_SIDE_EFFECT",
                                    "file": rel_path,
                                    "removed_import": spec,
                                    "resolved": resolved,
                                    "message": f"Removed local bare side-effect import '{spec}' ({resolved}); verify its top-level initialization still executes on boot.",
                                })
                    continue

                unaccounted = []
                for h in se_hits:
                    sf = _strip_dot_slash(str(h["file"]))
                    entry_reimported = (
                        (eff_reimported is not None and sf in eff_reimported)
                        or _is_module_reimported_in_text(sf, spec, all_added_combined, aliases)
                    )
                    if not entry_reimported:
                        unaccounted.append(h)
                key = (rel_path, spec, tuple(sorted({str(h["file"]) for h in unaccounted})))
                if unaccounted and key not in reported_se_pairs:
                    reported_se_pairs.add(key)
                    if g4_exempt_reason:
                        if g4_notes is not None:
                            g4_notes.append(f"G4 suppressed in {rel_path} for '{spec}' ({resolved}) via {g4_exempt_reason}.")
                    else:
                        warnings.append({
                            "gate": "G4_DELETED_IMPORT_SIDE_EFFECT",
                            "file": rel_path,
                            "removed_import": spec,
                            "resolved": resolved,
                            "message": "Removed static import whose dependency chain executes top-level side effects! Verify they still run on boot.",
                            "side_effects": unaccounted[:4],
                        })

    # 5. Track replaced .png/.gif/.jpg -> .webp/.avif assets (exempt multiline <picture>)
    if ext in ASSET_SEARCH_EXTS:
        rem_text = "\n".join(removed_lines)
        matched_pairs = extract_replaced_asset_pairs(rem_text, added_text)
        if matched_pairs:
            comment_stripped_cur = strip_comments_only(raw_current)
            pic_ranges = picture_line_ranges(comment_stripped_cur)
            cur_lines = comment_stripped_cur.splitlines()
            for norm_stem, old_ext_l in sorted(matched_pairs):
                target = f"{norm_stem}.{old_ext_l}"
                target_re = _asset_ref_regex(target)
                non_pic_present = False
                pic_present = False
                for idx, line in enumerate(cur_lines, 1):
                    if target_re.search(line):
                        if line_in_ranges(idx, pic_ranges):
                            pic_present = True
                        else:
                            non_pic_present = True
                if not (pic_present and not non_pic_present):
                    replaced_assets.add((norm_stem, old_ext_l, pkg_rel))

    # v1.2 Advisory Gates G12-G15 (strictly skipped under --mid to preserve sub-second guardrail)
    if not mid_mode and ext in CODE_EXTS and raw_current:
        is_sfc_v12 = ext in (".vue", ".svelte")
        script_v12 = extract_sfc_scripts(raw_current) if is_sfc_v12 else raw_current
        if not is_test:
            g12 = check_g12_single_file_bloat(
                rel_path,
                raw_current,
                raw_base,
                max_lines=max_single_file_lines,
                generated_globs=generated_globs,
                allowlist_globs=allow_map.get("G12_SINGLE_FILE_BLOAT", ()),
                exemptions=file_exemptions,
            )
            if g12:
                warnings.append(g12)
            if forbidden_wire_methods:
                warnings.extend(
                    check_g13_forbidden_wire_methods(
                        rel_path,
                        script_v12,
                        added_line_nums,
                        forbidden_wire_methods,
                        exemptions=file_exemptions,
                    )
                )
            warnings.extend(
                check_g14_external_fetch(
                    rel_path,
                    script_v12,
                    added_line_nums,
                    generated_globs=generated_globs,
                    safe_fetch_helpers=safe_fetch_helpers,
                    first_party_api_hosts=first_party_api_hosts,
                    allowlist_globs=allow_map.get("G14_EXTERNAL_FETCH_NO_REDIRECT", ()),
                    exemptions=file_exemptions,
                    is_frontend=is_frontend,
                )
            )
        else:
            warnings.extend(
                check_g15_test_silent_return_guard(
                    rel_path,
                    script_v12,
                    added_line_nums,
                    allowlist_globs=allow_map.get("G15_TEST_SILENT_RETURN_GUARD", ()),
                    exemptions=file_exemptions,
                )
            )

    return errors, warnings, replaced_assets


def _iter_repo_asset_scan_files(
    repo: Path,
    use_worktree: bool,
    *,
    reader: Optional[RepoReader] = None,
    cur_ref: Optional[str] = None,
) -> List[str]:
    """Enumerate all business source/style/HTML files across repo (Mode B isolated via RepoReader)."""
    files: Set[str] = set()
    if reader is not None and (reader.audit_mode or (cur_ref is not None and cur_ref != "WORKTREE")):
        files.update(reader.list_tree(cur_ref))
    else:
        rc_t, tracked, _ = git_run(repo, "ls-files")
        if rc_t == 0:
            files.update(f.strip() for f in tracked.splitlines() if f.strip())
        if use_worktree:
            rc_u, untracked, _ = git_run(repo, "ls-files", "--others", "--exclude-standard")
            if rc_u == 0:
                files.update(f.strip() for f in untracked.splitlines() if f.strip())

    out: List[str] = []
    for f in sorted(files):
        p = Path(f)
        if p.suffix.lower() not in ASSET_SEARCH_EXTS:
            continue
        if any(part in SKIP_REPO_DIRS for part in p.parts):
            continue
        if is_test_file(f):
            continue
        out.append(f)
    return out


def _scan_replaced_asset_residuals(
    repo: Path,
    reader: RepoReader,
    cur_ref: Optional[str],
    use_worktree: bool,
    replaced_assets: Set[Tuple[str, str, str]],
) -> List[Dict[str, object]]:
    if not replaced_assets:
        return []
    errors: List[Dict[str, object]] = []
    scan_files = _iter_repo_asset_scan_files(repo, use_worktree, reader=reader, cur_ref=cur_ref)

    seen_targets: Set[Tuple[str, str, str]] = set()
    for norm_stem, old_ext, origin_pkg in sorted(replaced_assets):
        dedup_key = (norm_stem.lower(), old_ext.lower(), origin_pkg)
        if dedup_key in seen_targets:
            continue
        seen_targets.add(dedup_key)

        target = f"{norm_stem}.{old_ext}"
        target_re = _asset_ref_regex(target)
        restrict_pkg = origin_pkg not in ("", ".") and (
            "/" not in norm_stem or origin_pkg.startswith(("apps/", "web/"))
        )
        pkg_prefix = origin_pkg.rstrip("/") + "/" if restrict_pkg else ""

        leftovers: List[str] = []
        for rel in scan_files:
            if restrict_pkg and not (rel == origin_pkg or rel.startswith(pkg_prefix)):
                continue
            content = reader.read(cur_ref, rel)
            if not content or not target_re.search(content):
                continue
            comment_stripped = strip_comments_only(content)
            if not target_re.search(comment_stripped):
                continue
            pic_ranges = picture_line_ranges(comment_stripped)
            is_html = Path(rel).suffix.lower() == ".html"
            social_meta_ranges = _social_meta_line_ranges(comment_stripped) if is_html else []
            orig_lines = content.splitlines()
            for idx, stripped_line in enumerate(comment_stripped.splitlines(), 1):
                if not target_re.search(stripped_line):
                    continue
                if line_in_ranges(idx, pic_ranges) or "<picture" in stripped_line.lower():
                    continue
                if social_meta_ranges and line_in_ranges(idx, social_meta_ranges):
                    continue
                raw_disp = orig_lines[idx - 1].strip() if idx - 1 < len(orig_lines) else stripped_line.strip()
                leftovers.append(f"{rel}:{idx}:{raw_disp[:100]}")
                if len(leftovers) >= 8:
                    break
            if len(leftovers) >= 8:
                break

        if leftovers:
            errors.append({
                "gate": "G5_REPLACED_ASSET_RESIDUAL",
                "asset": target,
                "message": f"Replaced {target} with modern format, but leftover reference(s) remain outside <picture> (risk: duplicate download).",
                "leftovers": leftovers[:5],
            })
    return errors


def _extract_finding_rel_path(finding: Dict[str, object], packages: Sequence[Dict[str, object]]) -> str:
    raw = str(finding.get("file", "")).strip()
    if not raw:
        return ""
    if ": " in raw:
        prefix = raw.split(": ", 1)[0].strip()
        if prefix == "." or any(str(p.get("rel_dir", ".")) == prefix for p in packages):
            return f"{prefix}/__probe__" if prefix != "." else ""
    return raw


def _effective_stack_for_finding(
    finding: Dict[str, object],
    repo_stack_tags: Sequence[str],
    *,
    repo: Optional[Path] = None,
    packages: Sequence[Dict[str, object]] = (),
    pkg_stack_cache: Optional[Dict[str, Set[str]]] = None,
    reader: Optional[RepoReader] = None,
    cur_ref: Optional[str] = None,
    diff_matched_domains: Sequence[str] = (),
) -> Set[str]:
    eff = {str(t).strip().lower() for t in repo_stack_tags if str(t).strip()}
    raw_file = _extract_finding_rel_path(finding, packages)
    if repo is not None and raw_file and len(packages) > 1:
        pkg_rel = _pkg_dir_for_file(raw_file, packages)
        if pkg_rel and pkg_rel != ".":
            cache = pkg_stack_cache if pkg_stack_cache is not None else {}
            if pkg_rel not in cache:
                sub_info = detect_repo_stack(
                    repo,
                    scope_files=[f"{pkg_rel}/__probe__"],
                    reader=reader,
                    ref=cur_ref,
                )
                sub_tags = {
                    str(t).strip().lower() for t in sub_info.get("stack_tags", []) if str(t).strip()
                }
                sub_tags.update(str(d).strip().lower() for d in diff_matched_domains if str(d).strip())
                cache[pkg_rel] = sub_tags
            if cache[pkg_rel]:
                eff = set(cache[pkg_rel])

    file_hint = str(finding.get("file", "")).lower()
    if file_hint.endswith(".vue"):
        eff = (eff - {"react", "nextjs", "svelte"}) | {"vue"}
    elif file_hint.endswith(".svelte"):
        eff = (eff - {"react", "nextjs", "vue", "nuxt"}) | {"svelte"}
    elif file_hint.endswith((".tsx", ".jsx")):
        eff = eff - {"vue", "nuxt", "svelte"}
    if file_hint.endswith((".ts", ".tsx")):
        eff.add("typescript")
    return eff


def _attach_graduated_postmortems(
    findings: List[Dict[str, object]],
    gate_map: Dict[str, List[Dict[str, object]]],
    repo_stack_tags: Sequence[str],
    *,
    repo: Optional[Path] = None,
    packages: Sequence[Dict[str, object]] = (),
    reader: Optional[RepoReader] = None,
    cur_ref: Optional[str] = None,
    diff_matched_domains: Sequence[str] = (),
) -> None:
    pkg_stack_cache: Dict[str, Set[str]] = {}
    for item in findings:
        gate = str(item.get("gate", ""))
        candidates = gate_map.get(gate) or []
        if not candidates:
            continue
        eff_stack = _effective_stack_for_finding(
            item,
            repo_stack_tags,
            repo=repo,
            packages=packages,
            pkg_stack_cache=pkg_stack_cache,
            reader=reader,
            cur_ref=cur_ref,
            diff_matched_domains=diff_matched_domains,
        )
        matched: List[Dict[str, str]] = []
        for r in candidates:
            pm_tags: Set[str] = {str(t).strip().lower() for t in (r.get("stack_tags") or []) if str(t).strip()}
            if not pm_tags or pm_tags.issubset(eff_stack):
                matched.append({"id": str(r["id"]), "doc_path": str(r["doc_path"])})
            if len(matched) >= 3:
                break
        if matched:
            item["related_postmortems"] = matched


def _mid_sensitive_reminders(rel_path: str) -> List[str]:
    """Emit 1-2 concise actionable reminders when --mid --file targets router / build / entry / auth-payment / i18n-init files."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    if is_test_file(norm):
        return []
    reminders: List[str] = []
    if ROUTER_PATH_RE.search(norm):
        reminders.append(
            f"Mid reminder ({norm} · router): wrap lazy routes with ErrorBoundary/errorComponent + local <Suspense> (or router.onError), and guard chunk-error reload against loops."
        )
    if BUILD_CONFIG_PATH_RE.search(norm):
        reminders.append(
            f"Mid reminder ({norm} · build/config): keep vendor vs app chunks isolated (no circular manualChunks), never cache 404/5xx as immutable, and verify build + typecheck."
        )
    if APP_ENTRY_PATH_RE.search(norm):
        reminders.append(
            f"Mid reminder ({norm} · app entry): keep global side-effect initializers explicit here, guard bootstrap dynamic import() with .catch() + splash cleanup."
        )
    if AUTH_PAYMENT_PATH_RE.search(norm):
        reminders.append(
            f"Mid reminder ({norm} · auth/payment): preload lazy dependencies BEFORE irreversible submit/payment calls and verify error/retry paths."
        )
    if I18N_INIT_PATH_RE.search(norm):
        reminders.append(
            f"Mid reminder ({norm} · i18n init): normalize canonical lowercase locale codes, await initial bundle before mount (initImmediate:false), and guard catch fallbacks with a monotonic request token."
        )
    return reminders[:2]


# _collect_clean_added_code is re-exported cleanly via _lib/diff_utils.py
_collect_clean_added_code = collect_clean_added_code


def _resolve_git_state_path(repo: Path, filename: str) -> Optional[Path]:
    rc, out, _ = git_run(repo, "rev-parse", "--git-dir")
    if rc != 0 or not out.strip():
        return None
    p = Path(out.strip())
    gdir = p if p.is_absolute() else (repo / p).resolve()
    return gdir / filename


def _read_reviewed_green_state(repo: Path, branch: str) -> Optional[Dict[str, object]]:
    st_path = _resolve_git_state_path(repo, "code-guard-state.json")
    if st_path is None or not st_path.is_file():
        return None
    try:
        data = json.loads(st_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return None
    branches = data.get("branches") if isinstance(data, dict) else None
    if not isinstance(branches, dict):
        return None
    rec = branches.get(branch)
    return rec if isinstance(rec, dict) else None


def _write_reviewed_green_state(
    repo: Path,
    branch: str,
    base_sha: str,
    head_sha: str,
) -> Tuple[bool, str]:
    """Write Mode A T2_FULL GREEN SHA into `.git/code-guard-state.json` ONLY when worktree is strictly clean."""
    if not is_strict_clean_worktree(repo):
        return False, "Refused to write .git/code-guard-state.json: working tree is dirty (commit/clean changes first)."
    st_path = _resolve_git_state_path(repo, "code-guard-state.json")
    if st_path is None:
        return False, "Cannot resolve .git directory for code-guard-state.json."
    data: Dict[str, object] = {"version": 1, "branches": {}}
    if st_path.is_file():
        try:
            loaded = json.loads(st_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict) and isinstance(loaded.get("branches"), dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            pass
    branches = data.setdefault("branches", {})
    if isinstance(branches, dict):
        branches[branch] = {
            "branch": branch,
            "base_sha": base_sha,
            "last_reviewed_sha": head_sha,
            "verdict": "GREEN",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    st_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True, str(st_path)


def _evaluate_incremental_since_reviewed(
    repo: Path,
    *,
    requested_sha: Optional[str],
    base_sha: Optional[str],
    head_sha: Optional[str],
    use_worktree: bool,
    config_modified: bool,
    generated_globs: Sequence[str],
    reader: RepoReader,
    cur_ref: Optional[str],
) -> Optional[Dict[str, object]]:
    """Evaluate all 5 Fail-Closed invariants for Mode A `--since-reviewed [sha]` incremental re-push."""
    if requested_sha is None:
        return None
    branch = git_current_branch(repo)
    saved = _read_reviewed_green_state(repo, branch)
    if requested_sha == "auto":
        if not saved:
            return {"eligible": False, "reason": "no_recorded_green_sha_for_branch"}
        target_sha = str(saved.get("last_reviewed_sha", "")).strip()
        recorded_base = str(saved.get("base_sha", "")).strip()
    else:
        target_sha = git_ref_sha(repo, requested_sha) or ""
        recorded_base = str(saved.get("base_sha", "")).strip() if saved else (base_sha or "")

    if not target_sha or not head_sha or not base_sha:
        return {"eligible": False, "reason": "missing_sha_context"}
    if recorded_base and recorded_base != base_sha:
        return {"eligible": False, "reason": "base_sha_changed_after_rebase"}
    rc_anc, _, _ = git_run(repo, "merge-base", "--is-ancestor", target_sha, head_sha)
    if rc_anc != 0:
        return {"eligible": False, "reason": "last_reviewed_sha_not_ancestor"}
    if config_modified:
        return {"eligible": False, "reason": "config_modified"}

    inc_ctx = collect_diff_context(repo, base=target_sha, head="HEAD", worktree=use_worktree)
    if inc_ctx.get("internal_config_files"):
        return {"eligible": False, "reason": "incremental_config_modified"}
    inc_files = list(inc_ctx.get("changed_files", []))
    inc_diff = str(inc_ctx.get("diff_text", ""))
    inc_by_file = parse_diff_by_file(inc_diff) if inc_diff else {}
    prod_files = [
        f for f in inc_files
        if not is_test_file(f) and not is_generated_file(f, generated_globs) and Path(f).suffix.lower() in CODE_EXTS
    ]
    prod_delta_loc = sum(
        len((inc_by_file.get(f) or {}).get("added") or []) + len((inc_by_file.get(f) or {}).get("removed") or [])  # type: ignore[arg-type]
        for f in prod_files
    )
    if prod_delta_loc > 50 or len(prod_files) > 4:
        return {
            "eligible": False,
            "reason": f"delta_exceeds_limit (loc={prod_delta_loc}, files={len(prod_files)})",
        }
    inc_contract = extract_shared_contract_digest(
        repo,
        inc_files,
        inc_by_file,
        reader,
        cur_ref,
        generated_globs=generated_globs,
        include_full_pr_index=False,
    )
    if inc_contract.get("items"):
        return {"eligible": False, "reason": "incremental_breaking_contract_signature_change"}

    return {
        "eligible": True,
        "last_reviewed_sha": target_sha,
        "base_sha": base_sha,
        "prod_delta_loc": prod_delta_loc,
        "prod_delta_files": len(prod_files),
        "changed_files": inc_files,
        "downstream_callers": inc_contract.get("downstream_callers", []),
    }


def _collect_merged_forbidden_wire_methods(
    repo: Path,
    stack_info: Dict[str, object],
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Merge declarative `forbidden_wire_methods` from matched domain packs + `.code-guard/config.json`."""
    active_doms = {
        str(d.get("domain", "")).lower()
        for d in (stack_info.get("matched_domains") or [])
        if isinstance(d, dict)
    }
    active_doms.update(str(d).lower() for d in (stack_info.get("diff_matched_domains") or []))
    rules: List[Dict[str, str]] = []
    seen: Set[str] = set()
    for pack in discover_domain_packs(SKILL_ROOT):
        if str(pack.get("domain", "")).lower() not in active_doms:
            continue
        for item in pack.get("forbidden_wire_methods", []) or []:
            if not isinstance(item, dict):
                continue
            m = str(item.get("method", "")).strip()
            if m and m not in seen:
                seen.add(m)
                rules.append({
                    "method": m,
                    "replacement": str(item.get("replacement", "")).strip(),
                    "protocol": str(item.get("protocol", "wire")).strip() or "wire",
                })
    for item in read_config_forbidden_wire_methods(repo, reader=reader, ref=ref):
        m = str(item.get("method", "")).strip()
        if m and m not in seen:
            seen.add(m)
            rules.append(item)
    return rules


def _append_trial_log(
    trial_log: Optional[str],
    *,
    tier: str,
    profile: str,
    escalation_signals: Sequence[str],
    warnings: Sequence[Dict[str, object]],
    probe_auth_401_count: int = 0,
) -> None:
    if not trial_log:
        return
    p = Path(trial_log)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "tier": tier,
            "profile": profile,
            "escalation_signals": list(escalation_signals),
            "g14_hits": sum(1 for w in warnings if str(w.get("gate", "")) == "G14_EXTERNAL_FETCH_NO_REDIRECT"),
            "g15_hits": sum(1 for w in warnings if str(w.get("gate", "")) == "G15_TEST_SILENT_RETURN_GUARD"),
            "probe_auth_401_count": probe_auth_401_count,
        }
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _invalid_repo_result(repo: Path, reason: str, mode: str = "post") -> Dict[str, object]:
    return {
        "ok": False,
        "status": "INVALID_REPO",
        "mode": mode,
        "repo_checks_executed": False,
        "pending_checks": [],
        "changed_files_total": 0,
        "changed_code_files": 0,
        "error_count": 1,
        "warning_count": 0,
        "errors": [
            {
                "gate": "G0_INVALID_REPO",
                "file": str(repo),
                "message": reason,
            }
        ],
        "warnings": [],
        "notes": [],
        "matched_postmortems": [],
    }


def _apply_strict_degraded_policy(
    errors: List[Dict[str, object]],
    warnings: List[Dict[str, object]],
    notes: List[str],
    strict_degraded: bool,
) -> None:
    """When --strict-degraded is active, promote high-confidence G4/G9 warnings into blocking errors."""
    if not strict_degraded or not warnings:
        return
    remaining_warnings: List[Dict[str, object]] = []
    promoted_count = 0
    for w in warnings:
        gate_id = str(w.get("gate", ""))
        if gate_id in STRICT_BLOCKING_WARNING_GATES:
            promoted = dict(w)
            promoted["strict_promoted"] = True
            errors.append(promoted)
            promoted_count += 1
        else:
            remaining_warnings.append(w)
    if promoted_count > 0:
        warnings[:] = remaining_warnings
        notes.append(
            f"--strict-degraded escalated {promoted_count} high-confidence G4/G9 warning(s) to blocking errors."
        )


def run_mid_file_gate(
    repo: Path,
    file_paths: Sequence[str],
    *,
    strict_degraded: bool = False,
    allow_deleted_side_effect: bool = False,
) -> Dict[str, object]:
    """Sub-second Mid-Write single-file micro-guardrail (--mid --file <relpath>)."""
    if not repo.exists() or not repo.is_dir():
        return _invalid_repo_result(repo, f"Repository path does not exist or is not a directory: {repo}", mode="mid")

    repo_resolved = repo.resolve()
    checked_files: List[str] = []
    tracked_map: Dict[str, bool] = {}
    missing_files: List[str] = []
    for raw_f in file_paths:
        cand_abs = (repo_resolved / raw_f).resolve()
        rel = os.path.relpath(str(cand_abs), str(repo_resolved)).replace("\\", "/")
        escaped = rel == ".." or rel.startswith("../")
        if escaped:
            rel = raw_f.replace("\\", "/").lstrip("./")
            exists_on_disk = False
        else:
            exists_on_disk = cand_abs.is_file()
        rc_tr, _, _ = git_run(repo_resolved, "ls-files", "--error-unmatch", "--", rel)
        is_tracked = (not escaped) and (rc_tr == 0)
        checked_files.append(rel)
        tracked_map[rel] = is_tracked
        if not exists_on_disk and not is_tracked:
            missing_files.append(rel)

    if missing_files:
        return {
            "ok": False,
            "status": "FILE_NOT_FOUND",
            "mode": "mid",
            "repo_checks_executed": False,
            "pending_checks": [],
            "files_checked": checked_files,
            "missing_files": missing_files,
            "changed_files_total": 0,
            "changed_code_files": 0,
            "error_count": len(missing_files),
            "warning_count": 0,
            "errors": [
                {
                    "gate": "G0_FILE_NOT_FOUND",
                    "file": mf,
                    "message": f"Target --file '{mf}' does not exist on disk and is not tracked by git. Check for path typos.",
                }
                for mf in missing_files
            ],
            "warnings": [],
            "notes": [],
            "matched_postmortems": [],
        }

    stack_info = detect_repo_stack(repo, scope_files=checked_files or None)
    packages = stack_info.get("packages", [])
    reader = RepoReader(repo)
    aliases = load_path_aliases(repo)
    eb_re_cache: Dict[str, re.Pattern] = {}
    lazy_helpers_cache: Dict[str, List[str]] = {}
    shell_eb_cache: Dict[str, bool] = {}
    vue_router_err_cache: Dict[str, bool] = {}
    react_router_eb_cache: Dict[str, bool] = {}

    irrev_names = sorted(set(UNIVERSAL_IRREVERSIBLE_CALLS) | set(stack_info.get("irreversible_calls", [])))
    irreversible_re = re.compile(r"\b(" + "|".join(re.escape(x) for x in irrev_names) + r")\s*\(") if irrev_names else None

    errors: List[Dict[str, object]] = []
    warnings: List[Dict[str, object]] = []
    notes: List[str] = []
    replaced_assets: Set[Tuple[str, str, str]] = set()

    resolved_base, _ = resolve_base_ref(repo, "auto")
    head_sha = git_ref_sha(repo, "HEAD")
    cmp_ref: Optional[str] = None
    if head_sha and resolved_base:
        if resolved_base == EMPTY_TREE_SHA:
            cmp_ref = EMPTY_TREE_SHA
        else:
            rc_mb, mb_out, _ = git_run(repo, "merge-base", resolved_base, "HEAD")
            cmp_ref = mb_out.strip() if (rc_mb == 0 and mb_out.strip()) else resolved_base

    mid_by_file: Dict[str, Dict[str, object]] = {}
    mid_base_map: Dict[str, Optional[str]] = {}
    for rel in checked_files:
        notes.extend(_mid_sensitive_reminders(rel))
        is_tracked = tracked_map.get(rel, False)
        if cmp_ref is not None and head_sha:
            rc_d, diff_out, _ = git_run(repo, "diff", "-U3", cmp_ref, "--", rel)
            if rc_d == 0 and diff_out.strip():
                by_file = parse_diff_by_file(diff_out)
                hunks = by_file.get(rel, {"added": [], "removed": []})
                base_ref: Optional[str] = cmp_ref
            elif is_tracked:
                hunks = {"added": [], "removed": []}
                base_ref = cmp_ref
            else:
                content = reader.read("WORKTREE", rel) or ""
                hunks = {"added": [(i, l) for i, l in enumerate(content.splitlines(), 1)], "removed": []}
                base_ref = None
        else:
            content = reader.read("WORKTREE", rel) or ""
            hunks = {"added": [(i, l) for i, l in enumerate(content.splitlines(), 1)], "removed": []}
            base_ref = None
        mid_by_file[rel] = hunks
        mid_base_map[rel] = base_ref

    reimported_files, added_raw_specs = _collect_added_reimport_targets(
        mid_by_file, reader, "WORKTREE", cmp_ref, aliases
    )
    all_added_mid = _collect_clean_added_code(mid_by_file, reader, "WORKTREE")

    for rel in checked_files:
        hunks = mid_by_file[rel]
        base_ref = mid_base_map[rel]
        pkg_rel = _pkg_dir_for_file(rel, packages)  # type: ignore[arg-type]
        if pkg_rel not in eb_re_cache:
            custom_eb = read_config_error_boundary_components(repo, [pkg_rel] if pkg_rel != "." else None)
            eb_re_cache[pkg_rel] = _build_error_boundary_re(custom_eb)
        pkg_eb_re = eb_re_cache[pkg_rel]
        if pkg_rel not in lazy_helpers_cache:
            lazy_helpers_cache[pkg_rel] = read_config_lazy_helpers(repo, [pkg_rel] if pkg_rel != "." else None)
        if pkg_rel not in shell_eb_cache:
            shell_eb_cache[pkg_rel] = _shell_has_error_boundary(reader, "WORKTREE", repo, pkg_rel, eb_re=pkg_eb_re)
        if pkg_rel not in vue_router_err_cache:
            vue_router_err_cache[pkg_rel] = _pkg_has_router_error_handler(
                reader, "WORKTREE", repo, pkg_rel, eb_re=pkg_eb_re, check_vue_on_error=True
            )
        if pkg_rel not in react_router_eb_cache:
            react_router_eb_cache[pkg_rel] = _pkg_has_router_error_handler(
                reader, "WORKTREE", repo, pkg_rel, eb_re=pkg_eb_re, check_vue_on_error=False
            )
        f_errs, f_warns, f_assets = _check_single_file(
            rel,
            hunks,
            reader,
            base_ref,
            "WORKTREE",
            aliases,
            shell_eb_cache[pkg_rel],
            irreversible_re,
            all_added_mid,
            mid_mode=True,
            pkg_rel=pkg_rel,
            eb_re=pkg_eb_re,
            vue_router_has_err=vue_router_err_cache[pkg_rel],
            react_router_entry_has_eb=react_router_eb_cache[pkg_rel],
            lazy_helpers=lazy_helpers_cache[pkg_rel],
            reimported_files=reimported_files,
            added_raw_specs=added_raw_specs,
            allow_deleted_side_effect=allow_deleted_side_effect,
            g4_notes=notes,
        )
        errors.extend(f_errs)
        warnings.extend(f_warns)
        replaced_assets.update(f_assets)

    if replaced_assets:
        errors.extend(_scan_replaced_asset_residuals(repo, reader, "WORKTREE", True, replaced_assets))

    _apply_strict_degraded_policy(errors, warnings, notes, strict_degraded)

    gate_map = load_graduated_by_gate(repo=repo, stack_info=stack_info)
    _attach_graduated_postmortems(errors, gate_map, stack_info["stack_tags"], repo=repo, packages=packages)  # type: ignore[arg-type]
    _attach_graduated_postmortems(warnings, gate_map, stack_info["stack_tags"], repo=repo, packages=packages)  # type: ignore[arg-type]

    return {
        "ok": len(errors) == 0,
        "status": "PASS" if len(errors) == 0 else "FAIL",
        "mode": "mid",
        "repo_checks_executed": False,
        "pending_checks": [],
        "files_checked": checked_files,
        "changed_files_total": len(checked_files),
        "changed_code_files": sum(1 for f in checked_files if Path(f).suffix.lower() in CODE_EXTS),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "notes": notes,
        "matched_postmortems": [],
    }


def run_gates(
    repo: Path,
    base: str = "auto",
    head: str = "HEAD",
    max_code_files: Optional[int] = None,
    run_repo_checks: bool = False,
    worktree: Optional[bool] = None,
    override_tier: str = "auto",
    strict_degraded: bool = False,
    allow_deleted_side_effect: bool = False,
    *,
    audit_mode: bool = False,
    since_reviewed: Optional[str] = None,
    record_reviewed_green: bool = False,
    trial_log: Optional[str] = None,
) -> Dict[str, object]:
    if audit_mode and (worktree is True or run_repo_checks or since_reviewed is not None or record_reviewed_green):
        return {
            "ok": False,
            "status": "INVALID_ARGS",
            "mode": "post",
            "audit_mode": True,
            "error_count": 1,
            "warning_count": 0,
            "changed_files_total": 0,
            "changed_code_files": 0,
            "errors": [{
                "gate": "G0_INVALID_ARGS",
                "file": str(repo),
                "message": "--audit-mode is strictly read-only and mutually exclusive with --worktree, --run-repo-checks, --since-reviewed, and --record-reviewed-green.",
            }],
            "warnings": [],
            "notes": [],
            "matched_postmortems": [],
        }

    if not repo.exists() or not repo.is_dir():
        return _invalid_repo_result(repo, f"Repository path does not exist or is not a directory: {repo}", mode="post")
    if not is_git_repo(repo):
        return _invalid_repo_result(repo, f"Target --repo is not a valid git repository: {repo}", mode="post")

    eff_wt = False if audit_mode else worktree
    strict_refs = bool(audit_mode or (base.strip().lower() != "auto" and eff_wt is False))
    diff_ctx = collect_diff_context(repo, base=base, head=head, worktree=eff_wt, strict_refs=strict_refs)
    if diff_ctx.get("ref_error"):
        return {
            "ok": False,
            "status": "AUDIT_SHA_UNRESOLVED",
            "mode": "post",
            "audit_mode": audit_mode,
            "base": base,
            "base_sha": diff_ctx.get("base_sha"),
            "head": head,
            "head_sha": diff_ctx.get("head_sha"),
            "error_count": 1,
            "warning_count": 0,
            "changed_files_total": 0,
            "changed_code_files": 0,
            "errors": [{"gate": "G0_AUDIT_SHA_UNRESOLVED", "file": str(repo), "message": str(diff_ctx["ref_error"])}],
            "warnings": [],
            "notes": [],
            "matched_postmortems": [],
        }

    changed_files: List[str] = list(diff_ctx.get("changed_files", []))
    internal_config_files: List[str] = list(diff_ctx.get("internal_config_files", []))
    diff_text: str = str(diff_ctx.get("diff_text", ""))
    rename_only_stats: Dict[str, object] = dict(diff_ctx.get("rename_only_stats") or {})  # type: ignore[arg-type]
    use_worktree = bool(diff_ctx.get("use_worktree"))
    resolved_base = diff_ctx.get("base")
    base_sha = diff_ctx.get("base_sha")
    head_sha = diff_ctx.get("head_sha")
    compare_ref = str(diff_ctx.get("compare_ref") or resolved_base or "") or None
    cur_ref: Optional[str] = "WORKTREE" if use_worktree else str(head_sha or head)
    reader_ref = None if use_worktree else cur_ref
    reader = RepoReader(repo, ref=reader_ref, audit_mode=audit_mode)

    generated_globs = read_config_generated_globs(repo, reader=reader, ref=reader_ref)
    thresholds = read_config_thresholds(repo, reader=reader, ref=reader_ref)
    eff_max_code_files = (
        max_code_files
        if max_code_files is not None
        else (thresholds.get("max_code_files") or 15)
    )
    eff_max_single_file_lines = thresholds.get("max_single_file_lines") or 800
    safe_fetch_helpers = read_config_safe_fetch_helpers(repo, reader=reader, ref=reader_ref)
    first_party_api_hosts = read_config_first_party_api_hosts(repo, reader=reader, ref=reader_ref)
    gate_allowlist = read_config_gate_allowlist(repo, reader=reader, ref=reader_ref)

    by_file = parse_diff_by_file(diff_text) if diff_text else {}
    ui_micro_files = detect_ui_micro_edit_files(diff_text, generated_globs=generated_globs, max_lines=30) if diff_text else set()
    clean_added = collect_clean_added_code(by_file, reader, cur_ref, generated_globs=generated_globs) if by_file else ""
    clean_modified = (
        collect_clean_modified_code(
            by_file,
            reader,
            cur_ref,
            generated_globs=generated_globs,
            ui_micro_edit_files=ui_micro_files,
        )
        if by_file
        else ""
    )

    stack_info = detect_repo_stack(
        repo,
        scope_files=changed_files or None,
        reader=reader,
        ref=reader_ref,
        diff_text=diff_text,
        clean_added_code=clean_added,
        clean_modified_code=clean_modified,
    )
    packages = stack_info.get("packages", [])
    diff_matched_domains: List[str] = list(stack_info.get("diff_matched_domains", []))  # type: ignore[arg-type]

    tier_info = classify_tier(
        changed_files,
        diff_text,
        override_tier=override_tier,
        repo=repo,
        base_ref=compare_ref,
        cur_ref=cur_ref,
        packages=packages,  # type: ignore[arg-type]
        reader=reader,
        audit_mode=audit_mode,
        generated_globs=generated_globs,
        rename_only_stats=rename_only_stats,
    )
    code_files = [
        f for f in changed_files
        if Path(f).suffix.lower() in CODE_EXTS
        and not is_test_file(f)
        and not is_generated_file(f, generated_globs)
    ]

    if not changed_files and not internal_config_files:
        return {
            "ok": True,
            "status": "PASS",
            "mode": "post",
            "repo_checks_executed": False,
            "pending_checks": [],
            "base": resolved_base,
            "base_sha": base_sha,
            "head": "WORKTREE" if use_worktree else head,
            "head_sha": head_sha,
            "audit_mode": audit_mode,
            "use_worktree": use_worktree,
            "tier": tier_info["tier"],
            "stack_tags": stack_info["stack_tags"],
            "matched_domains": stack_info.get("matched_domains", []),
            "exemptions": [],
            "l1_signals": {
                "risk_domains": [],
                "diff_matched_domains": [],
                "config_modified": False,
                "internal_config_files": [],
                "advisory_gates": [],
                "test_assertion_net_delta": 0,
                "manual_probe_proofs": [],
                "escalation_signals": [],
            },
            "audit_sharding": {
                "recommended": False,
                "mode": "none",
                "profile": "none",
                "scope": "none",
                "escalation_reason": [],
                "reasons": ["empty_diff"],
                "metrics": {"non_test_code_files": 0, "non_test_loc": 0, "non_ui_logic_loc": 0, "touched_packages": []},
                "shards": [],
                "batches": [],
                "targeted_context": None,
                "incremental": None,
            },
            "shard_file_map": {"A": [], "B": [], "C": []},
            "shared_contract_digest": {
                "internal_config_files": [],
                "items": [],
                "modified_exports_body_only": [],
                "downstream_callers": [],
                "cross_file_symbol_index": [],
                "api_routes": [],
                "truncated": False,
            },
            "changed_files_total": 0,
            "changed_code_files": 0,
            "error_count": 0,
            "warning_count": 0,
            "errors": [],
            "warnings": [],
            "notes": ["Empty diff: 0 changed files."],
            "matched_postmortems": [],
        }

    aliases = load_path_aliases(repo, reader=reader, ref=reader_ref)
    eb_re_cache: Dict[str, re.Pattern] = {}
    lazy_helpers_cache: Dict[str, List[str]] = {}
    shell_eb_cache: Dict[str, bool] = {}
    vue_router_err_cache: Dict[str, bool] = {}
    react_router_eb_cache: Dict[str, bool] = {}

    irrev_names = sorted(set(UNIVERSAL_IRREVERSIBLE_CALLS) | set(stack_info.get("irreversible_calls", [])))
    irreversible_re = re.compile(r"\b(" + "|".join(re.escape(x) for x in irrev_names) + r")\s*\(") if irrev_names else None
    forbidden_wire_rules = _collect_merged_forbidden_wire_methods(repo, stack_info, reader=reader, ref=reader_ref)
    stack_tag_set = {str(t).lower() for t in stack_info.get("stack_tags", [])}
    is_frontend_repo = bool(stack_tag_set & {"react", "vue", "svelte", "angular", "nextjs", "nuxt"}) or not bool(
        stack_tag_set & {"node-backend"}
    )

    all_added_combined = clean_added
    reimported_files, added_raw_specs = _collect_added_reimport_targets(
        by_file, reader, cur_ref, compare_ref, aliases
    )

    errors: List[Dict[str, object]] = []
    warnings: List[Dict[str, object]] = []
    notes: List[str] = []
    collected_exemptions: List[Dict[str, object]] = []

    if diff_ctx.get("base_fallback"):
        notes.append(f"Requested base '{base}' not found; auto-resolved to '{resolved_base}'.")

    # 1. PR Scope Atomicity (G1 permanently non-blocking WARN, never escalates!)
    if len(code_files) > eff_max_code_files:
        warnings.append({
            "gate": "G1_PR_SCOPE",
            "message": f"Changed {len(code_files)} non-test code files (recommended <= {eff_max_code_files} for atomic low-risk PRs).",
            "files": code_files,
        })

    # 2-5. Per-file deterministic gates (G2-G15)
    replaced_assets: Set[Tuple[str, str, str]] = set()
    for f, hunks in by_file.items():
        pkg_rel = _pkg_dir_for_file(f, packages)  # type: ignore[arg-type]
        pkg_dirs_arg = [pkg_rel] if pkg_rel != "." else None
        if pkg_rel not in eb_re_cache:
            custom_eb = read_config_error_boundary_components(repo, pkg_dirs_arg, reader=reader, ref=reader_ref)
            eb_re_cache[pkg_rel] = _build_error_boundary_re(custom_eb)
        pkg_eb_re = eb_re_cache[pkg_rel]
        if pkg_rel not in lazy_helpers_cache:
            lazy_helpers_cache[pkg_rel] = read_config_lazy_helpers(repo, pkg_dirs_arg, reader=reader, ref=reader_ref)
        if pkg_rel not in shell_eb_cache:
            shell_eb_cache[pkg_rel] = _shell_has_error_boundary(reader, cur_ref, repo, pkg_rel, eb_re=pkg_eb_re)
        if pkg_rel not in vue_router_err_cache:
            vue_router_err_cache[pkg_rel] = _pkg_has_router_error_handler(
                reader, cur_ref, repo, pkg_rel, eb_re=pkg_eb_re, check_vue_on_error=True
            )
        if pkg_rel not in react_router_eb_cache:
            react_router_eb_cache[pkg_rel] = _pkg_has_router_error_handler(
                reader, cur_ref, repo, pkg_rel, eb_re=pkg_eb_re, check_vue_on_error=False
            )
        f_errs, f_warns, f_assets = _check_single_file(
            f,
            hunks,
            reader,
            compare_ref,
            cur_ref,
            aliases,
            shell_eb_cache[pkg_rel],
            irreversible_re,
            all_added_combined,
            mid_mode=False,
            pkg_rel=pkg_rel,
            eb_re=pkg_eb_re,
            vue_router_has_err=vue_router_err_cache[pkg_rel],
            react_router_entry_has_eb=react_router_eb_cache[pkg_rel],
            lazy_helpers=lazy_helpers_cache[pkg_rel],
            reimported_files=reimported_files,
            added_raw_specs=added_raw_specs,
            allow_deleted_side_effect=allow_deleted_side_effect,
            g4_notes=notes,
            generated_globs=generated_globs,
            max_single_file_lines=eff_max_single_file_lines,
            forbidden_wire_methods=forbidden_wire_rules,
            safe_fetch_helpers=safe_fetch_helpers,
            first_party_api_hosts=first_party_api_hosts,
            gate_allowlist=gate_allowlist,
            is_frontend=is_frontend_repo,
            collected_exemptions=collected_exemptions,
        )
        errors.extend(f_errs)
        warnings.extend(f_warns)
        replaced_assets.update(f_assets)

    # 5b. Whole-repo leftover replaced asset scan
    if replaced_assets:
        errors.extend(_scan_replaced_asset_residuals(repo, reader, cur_ref, use_worktree, replaced_assets))

    # 8. Package-manager-aware repo check:* / lint / typecheck / vue-tsc / tsc Project References (Mode A only)
    pending_checks: List[Dict[str, str]] = []
    if run_repo_checks:
        g8_errs, g8_warns, g8_notes = _run_repo_checks_and_tsc(
            repo, stack_info, changed_files, tier=str(tier_info["tier"])
        )
        errors.extend(g8_errs)
        warnings.extend(g8_warns)
        notes.extend(g8_notes)
    elif (not audit_mode) and tier_info["tier"] in ("T1", "T2"):
        pending_checks.append({
            "gate": "G8_REPO_CHECKS_NOT_RUN",
            "message": "T1/T2 尚未执行 --run-repo-checks（typecheck/lint/check:*），合并前请补跑",
        })

    _apply_strict_degraded_policy(errors, warnings, notes, strict_degraded)

    g13_hits = any(str(w.get("gate", "")) == "G13_FORBIDDEN_WIRE_METHOD" for w in warnings)
    g14_hits = any(str(w.get("gate", "")) == "G14_EXTERNAL_FETCH_NO_REDIRECT" for w in warnings)
    has_g6_error = any(str(e.get("gate", "")) == "G6_LAZY_IMPORT_AFTER_SIDE_EFFECT" for e in errors)
    risk_info = classify_risk_domains(
        changed_files,
        by_file,
        diff_matched_domains=diff_matched_domains,
        stack_tags=stack_info.get("stack_tags", []),  # type: ignore[arg-type]
        generated_globs=generated_globs,
        g13_hits=g13_hits,
        g14_hits=g14_hits,
        first_party_api_hosts=first_party_api_hosts,
        safe_fetch_helpers=safe_fetch_helpers,
    )
    non_test_loc = int(tier_info.get("loc_changed", 0))  # type: ignore[arg-type]
    non_ui_logic_loc = compute_non_ui_logic_loc(by_file, generated_globs=generated_globs)
    test_assertion_net_delta = compute_test_assertion_net_delta(by_file)
    touched_pkgs = sorted({_pkg_dir_for_file(f, packages) for f in changed_files}) or ["."]  # type: ignore[arg-type]

    will_be_sharded = (non_test_loc > 600 or len(code_files) > 8) and (
        audit_mode or tier_info["tier"] == "T2" or bool(internal_config_files)
    )
    shared_contract_digest = extract_shared_contract_digest(
        repo,
        changed_files,
        by_file,
        reader,
        cur_ref,
        internal_config_files=internal_config_files,
        generated_globs=generated_globs,
        include_full_pr_index=will_be_sharded,
        renamed_new_paths=rename_only_stats.get("renamed_new_paths", []),  # type: ignore[arg-type]
    )

    manual_probe_proofs = [] if audit_mode else load_valid_manual_proofs(repo)
    incremental_info = (
        None
        if audit_mode
        else _evaluate_incremental_since_reviewed(
            repo,
            requested_sha=since_reviewed,
            base_sha=str(base_sha) if base_sha else None,
            head_sha=str(head_sha) if head_sha else None,
            use_worktree=use_worktree,
            config_modified=bool(internal_config_files),
            generated_globs=generated_globs,
            reader=reader,
            cur_ref=cur_ref,
        )
    )

    audit_sharding = compute_audit_sharding(
        tier=str(tier_info["tier"]),
        tier_reasons=tier_info.get("reasons", []),  # type: ignore[arg-type]
        audit_mode=audit_mode,
        changed_files=changed_files,
        internal_config_files=internal_config_files,
        by_file=by_file,
        non_test_code_files=len(code_files),
        non_test_loc=non_test_loc,
        non_ui_logic_loc=non_ui_logic_loc,
        touched_packages=touched_pkgs,
        rename_only_stats=rename_only_stats,
        warnings=warnings,
        exemptions=collected_exemptions,
        risk_info=risk_info,
        diff_matched_domains=diff_matched_domains,
        shared_contract_digest=shared_contract_digest,
        test_assertion_net_delta=test_assertion_net_delta,
        has_g6_error=has_g6_error,
        incremental_info=incremental_info,
    )
    eff_tier = str(audit_sharding.pop("effective_tier_override", None) or tier_info["tier"])
    escalation_signals: List[str] = list(audit_sharding.get("escalation_reason") or [])  # type: ignore[arg-type]

    shard_file_map = build_shard_file_map(
        mode=str(audit_sharding.get("mode", "none")),
        changed_files=changed_files,
        by_file=by_file,
        reader=reader,
        cur_ref=cur_ref,
        diff_matched_domains=diff_matched_domains,
        generated_globs=generated_globs,
    )

    advisory_gates = sorted({
        str(w.get("gate", ""))
        for w in warnings
        if str(w.get("gate", "")) in (
            "G12_SINGLE_FILE_BLOAT",
            "G13_FORBIDDEN_WIRE_METHOD",
            "G14_EXTERNAL_FETCH_NO_REDIRECT",
            "G15_TEST_SILENT_RETURN_GUARD",
        )
    })
    l1_signals: Dict[str, object] = {
        "risk_domains": risk_info["risk_domains"],
        "diff_matched_domains": diff_matched_domains,
        "config_modified": bool(internal_config_files),
        "internal_config_files": internal_config_files,
        "advisory_gates": advisory_gates,
        "test_assertion_net_delta": test_assertion_net_delta,
        "manual_probe_proofs": manual_probe_proofs,
        "escalation_signals": escalation_signals,
    }

    gate_map = load_graduated_by_gate(repo=repo, stack_info=stack_info, reader=reader, ref=reader_ref)
    _attach_graduated_postmortems(
        errors,
        gate_map,
        stack_info["stack_tags"],  # type: ignore[arg-type]
        repo=repo,
        packages=packages,  # type: ignore[arg-type]
        reader=reader,
        cur_ref=reader_ref,
        diff_matched_domains=diff_matched_domains,
    )
    _attach_graduated_postmortems(
        warnings,
        gate_map,
        stack_info["stack_tags"],  # type: ignore[arg-type]
        repo=repo,
        packages=packages,  # type: ignore[arg-type]
        reader=reader,
        cur_ref=reader_ref,
        diff_matched_domains=diff_matched_domains,
    )

    # 6. Progressive Postmortem Match (L2230 unified with `or bool(escalation_signals)`)
    if eff_tier != "T0" or errors or warnings or bool(escalation_signals):
        matched_postmortems = match_cases(
            repo,
            str(resolved_base or "auto"),
            head,
            [],
            top_k=3,
            precomputed_diff=(changed_files, diff_text),
            precomputed_stack=stack_info["stack_tags"],  # type: ignore[arg-type]
            precomputed_repo_stack=stack_info,
            audit_mode=audit_mode,
            reader=reader,
            ref=reader_ref,
        )
    else:
        matched_postmortems = []

    has_check_unavailable = any(
        str(w.get("gate", "")) in ("G8_TYPECHECK_UNAVAILABLE", "G8_LINT_UNAVAILABLE") for w in warnings
    )
    ok = len(errors) == 0
    if not ok:
        gate_status = "FAIL"
    elif pending_checks:
        gate_status = "STATIC_ONLY_PASS"
    elif run_repo_checks and has_check_unavailable:
        gate_status = "DEGRADED_PASS"
    else:
        gate_status = "PASS"

    # Mode A clean-worktree green SHA persistence (strictly forbidden in Mode B or dirty worktree!)
    if (not audit_mode) and ok and base_sha and head_sha and (
        record_reviewed_green or (audit_sharding.get("profile") == "T2_FULL" and gate_status == "PASS")
    ):
        wrote_ok, wrote_msg = _write_reviewed_green_state(repo, git_current_branch(repo), str(base_sha), str(head_sha))
        if wrote_ok:
            notes.append(f"Recorded GREEN review SHA {str(head_sha)[:12]} to {wrote_msg}.")
        else:
            notes.append(wrote_msg)

    _append_trial_log(
        trial_log,
        tier=eff_tier,
        profile=str(audit_sharding.get("profile", "none")),
        escalation_signals=escalation_signals,
        warnings=warnings,
    )

    return {
        "ok": ok,
        "status": gate_status,
        "mode": "post",
        "repo_checks_executed": bool(run_repo_checks),
        "pending_checks": pending_checks,
        "base": resolved_base,
        "base_sha": base_sha,
        "head": "WORKTREE" if use_worktree else head,
        "head_sha": head_sha,
        "audit_mode": audit_mode,
        "use_worktree": use_worktree,
        "tier": eff_tier,
        "stack_tags": stack_info["stack_tags"],
        "matched_domains": stack_info.get("matched_domains", []),
        "exemptions": collected_exemptions,
        "l1_signals": l1_signals,
        "audit_sharding": audit_sharding,
        "shard_file_map": shard_file_map,
        "shared_contract_digest": shared_contract_digest,
        "changed_files_total": len(changed_files),
        "changed_code_files": len(code_files),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "notes": notes,
        "matched_postmortems": matched_postmortems,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Run L1 deterministic frontend PR hard gates + progressive postmortem match.")
    ap.add_argument("--repo", default=".", help="Git repository path")
    ap.add_argument("--base", default="auto", help="Base ref (default: auto-detect)")
    ap.add_argument("--head", default="HEAD", help="Head ref (or WORKTREE)")
    wt_group = ap.add_mutually_exclusive_group()
    wt_group.add_argument("--worktree", action="store_true", help="Force scanning staged/unstaged/untracked working tree")
    wt_group.add_argument("--no-worktree", action="store_true", help="Scan committed base...head diff only")
    ap.add_argument(
        "--audit-mode",
        action="store_true",
        help="Mode B strict read-only PR audit (forbids --worktree/--run-repo-checks/--since-reviewed; requires resolvable SHA)",
    )
    ap.add_argument("--mid", action="store_true", help="Sub-second Mid-Write single-file check mode")
    ap.add_argument("--file", action="append", default=[], help="Relative file path(s) to check in --mid mode")
    ap.add_argument("--max-code-files", type=int, default=None, help="Soft limit for atomic PR code files (CLI > config > 15)")
    ap.add_argument(
        "--run-repo-checks",
        action="store_true",
        help="Execute package.json check:*, lint, typecheck/type-check, and svelte-check/vue-tsc/tsc typecheck",
    )
    ap.add_argument(
        "--strict-degraded",
        action="store_true",
        help="Exit with code 3 on DEGRADED_PASS/STATIC_ONLY_PASS and block (exit 1) on G9 suppression comments or high-confidence G4 deleted side-effect imports",
    )
    ap.add_argument(
        "--allow-deleted-side-effect",
        action="store_true",
        help="Exempt intentional removal of legacy side-effect imports (G4) when retiring old modules/libraries",
    )
    ap.add_argument(
        "--since-reviewed",
        nargs="?",
        const="auto",
        default=None,
        help="Mode A incremental re-push against last GREEN reviewed SHA (omit SHA or pass 'auto' to read .git/code-guard-state.json)",
    )
    ap.add_argument(
        "--record-reviewed-green",
        action="store_true",
        help="Record current clean-worktree HEAD SHA as GREEN in .git/code-guard-state.json (Mode A only)",
    )
    ap.add_argument("--trial-log", default="", help="Append compact JSONL telemetry row for 3-5 day trial rollout")
    ap.add_argument("--tier", choices=["auto", "T0", "T1", "T2"], default="auto", help="Override automatic risk tier")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    args = ap.parse_args()

    if args.audit_mode and (args.worktree or args.run_repo_checks or args.since_reviewed is not None or args.record_reviewed_green):
        print(
            "ERROR: --audit-mode cannot be combined with --worktree, --run-repo-checks, --since-reviewed, or --record-reviewed-green.",
            file=sys.stderr,
        )
        sys.exit(2)

    repo = Path(args.repo).resolve()
    if args.mid:
        if not args.file:
            print("ERROR: --mid requires at least one --file <relative-path>.", file=sys.stderr)
            sys.exit(2)
        res = run_mid_file_gate(
            repo,
            args.file,
            strict_degraded=args.strict_degraded,
            allow_deleted_side_effect=args.allow_deleted_side_effect,
        )
    else:
        wt_flag: Optional[bool] = True if args.worktree else (False if (args.no_worktree or args.audit_mode) else None)
        res = run_gates(
            repo,
            args.base,
            args.head,
            args.max_code_files,
            run_repo_checks=args.run_repo_checks,
            worktree=wt_flag,
            override_tier=args.tier,
            strict_degraded=args.strict_degraded,
            allow_deleted_side_effect=args.allow_deleted_side_effect,
            audit_mode=args.audit_mode,
            since_reviewed=args.since_reviewed,
            record_reviewed_green=args.record_reviewed_green,
            trial_log=args.trial_log or None,
        )

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        pending_checks = res.get("pending_checks") or []
        if res.get("status") in ("INVALID_REPO", "FILE_NOT_FOUND", "AUDIT_SHA_UNRESOLVED", "INVALID_ARGS"):
            status = str(res["status"])
        elif not res["ok"]:
            status = "BLOCKED"
        elif res.get("status") in ("STATIC_ONLY_PASS", "DEGRADED_PASS"):
            status = str(res["status"])
        else:
            status = "PASS"
        tier_str = f" | tier={res['tier']}" if res.get("tier") else ""
        mode_str = " [MID]" if res.get("mode") == "mid" else (" [AUDIT]" if res.get("audit_mode") else "")
        pending_str = f" | pending_checks={len(pending_checks)}" if pending_checks else ""
        print(
            f"L1 PR GATE{mode_str}: {status}{tier_str} | files={res['changed_files_total']} "
            f"(code={res['changed_code_files']}) | errors={res['error_count']} | warnings={res['warning_count']}{pending_str}"
        )
        for pc in pending_checks:
            print(f"  [NOTICE] {pc['gate']}: {pc['message']}")
        for n in res.get("notes", []):
            print(f"  [INFO] {n}")
        if res["errors"]:
            print("\n=== ERRORS (MUST FIX BEFORE MERGE) ===")
            for e in res["errors"]:
                print(f"  [ERROR] {e['gate']} ({e.get('file') or e.get('asset')}): {e['message']}")
                for lo in e.get("leftovers", []):
                    print(f"      -> {lo}")
                for rp in e.get("related_postmortems", []):
                    print(f"      postmortem: {rp['id']} -> {rp['doc_path']}")
        if res["warnings"]:
            print("\n=== WARNINGS (REVIEW / VERIFY) ===")
            for w in res["warnings"]:
                loc = w.get("file") or "PR"
                print(f"  [WARN]  {w['gate']} ({loc}): {w['message']}")
                for se in w.get("side_effects", []):
                    print(f"      -> {se['file']}:{se['line']}  {se['code']}")
                for sp in w.get("samples", []):
                    if "depth" in sp:
                        print(f"      -> L{sp['line']} (depth={sp['depth']}): {sp['code']}")
                    elif "length" in sp:
                        print(f"      -> L{sp['line']} (len={sp['length']}): {sp['code']}")
                    else:
                        print(f"      -> L{sp['line']}: {sp['code']}")
                for rp in w.get("related_postmortems", []):
                    print(f"      postmortem: {rp['id']} -> {rp['doc_path']}")
        if res["matched_postmortems"]:
            print("\n=== MATCHED HISTORICAL POSTMORTEMS (Top-K Progressive Recall) ===")
            for pm in res["matched_postmortems"]:
                print(f"  [{pm['severity']}] {pm['id']} ({pm['domain']}): {pm['one_liner']}")
                if pm.get("fix_hint"):
                    print(f"      fix_hint: {pm['fix_hint']}")
                print(f"      doc: {pm['doc_path']}")
    if res.get("status") in ("INVALID_REPO", "FILE_NOT_FOUND", "AUDIT_SHA_UNRESOLVED", "INVALID_ARGS"):
        sys.exit(2)
    if not res["ok"]:
        sys.exit(1)
    if args.strict_degraded and res.get("status") in ("DEGRADED_PASS", "STATIC_ONLY_PASS"):
        sys.exit(3)
    sys.exit(0)


if __name__ == "__main__":
    main()
