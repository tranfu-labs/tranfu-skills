#!/usr/bin/env python3
"""Fast (<100ms), zero-dependency repository stack, git topology & risk-tier detector.

Python 3.9+ compatible (stdlib only). Supports:
- Monorepo workspaces (apps/*, packages/*, pnpm-workspace.yaml, package.json workspaces)
- Package manager detection (pnpm / yarn / bun / npm)
- Auto Git base-branch resolution (origin/main -> origin/master -> main -> master -> HEAD~1)
- Uncommitted working-tree & untracked file diff synthesis (clean repos use base...HEAD)
- Dynamic domain pack discovery from references/domains/*.md (zero domain hardcoding)
- Objective Tier 0 / Tier 1 / Tier 2 risk classification + Pre-write (`--phase pre`) mode
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re
import shlex
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

# Re-export shared infrastructure from _lib for 100% backward compatibility
from _lib.config import (  # noqa: E402, F401
    DEP_TO_EXTRA_STACK_TAG,
    SKILL_ROOT,
    _iter_pr_gate_configs,
    _parse_frontmatter_list,
    _read_json_safe,
    discover_domain_packs,
    read_config_error_boundary_components,
    read_config_extra_stack_tags,
    read_config_generated_globs,
    read_config_irreversible_calls,
    read_config_lazy_helpers,
)
from _lib.diff_utils import (  # noqa: E402, F401
    APP_ENTRY_PATH_RE,
    AUTH_PAYMENT_PATH_RE,
    AUTH_POLICY_PATH_RE,
    BUILD_CONFIG_PATH_RE,
    BUNDLER_OR_ASSET_FILE_RE,
    DB_MIGRATION_PATH_RE,
    FRONTEND_API_CLIENT_EXCL_RE,
    GENERATED_FILE_RE,
    I18N_INIT_PATH_RE,
    JSX_TEXT_BETWEEN_TAGS_RE,
    NON_UI_LOGIC_DIR_RE,
    NON_UI_STEM_RE,
    PURE_CSS_PROP_LINE_RE,
    PURE_PLAIN_TEXT_LINE_RE,
    ROUTER_PATH_RE,
    SENSITIVE_PATH_RE,
    SERVER_HANDLER_PATH_RE,
    STATIC_JSX_TAG_NO_EXPR_RE,
    STYLE_FILE_RE,
    UI_COMPONENT_EXTS,
    UI_DISABLED_PROP_RE,
    UI_LOGIC_FORBIDDEN_PASS2_RE,
    UI_LOGIC_FORBIDDEN_RE,
    UI_SAFE_ATTR_STR_RE,
    UI_URL_OR_AUTH_STR_RE,
    _is_auth_payment_ui_component_only,
    _is_micro_copy_or_style_only_chunk,
    _is_pure_ui_text_or_css_line,
    _mask_ui_copy_and_style,
    collect_clean_added_code,
    collect_clean_modified_code,
    compute_non_ui_logic_loc,
    detect_ui_micro_edit_files,
    is_generated_file,
    parse_diff_by_file,
    split_diff_chunks_by_file,
)
from _lib.git_env import (  # noqa: E402, F401
    BINARY_EXTS,
    CODE_EXTS,
    CONVENTIONAL_BASES,
    DIFF_EXCLUDE_PATHSPECS,
    EMPTY_TREE_SHA,
    LOCKFILE_BASENAMES,
    STYLE_EXTS,
    TEXT_SCAN_EXTS,
    RepoReader,
    _collect_workspace_packages,
    _find_workspace_package_jsons,
    _has_origin_remote_refs,
    _is_ignored_diff_file,
    _is_worktree_dirty,
    _make_cached_module_reader,
    _nvm_node_bin_dirs,
    _parse_semver_tuple,
    _pm_exec_prefix,
    _porcelain_line_path,
    _read_module_text,
    _read_ref_text,
    _resolve_file_package_dir,
    _strip_dot_slash,
    _synthesize_new_file_diff,
    build_node_env,
    collect_diff_context,
    detect_package_manager,
    find_touched_shared_packages,
    git_ref_sha,
    git_run,
    is_git_repo,
    is_internal_config_path,
    is_internal_gate_path,
    is_lockfile_path,
    is_test_file,
    resolve_base_ref,
    resolve_js_bin,
)
from _lib.js_lexer import (  # noqa: E402, F401
    BARE_IMPORT_RE,
    EXPORT_FROM_RE,
    IMPORT_FROM_RE,
    JSONC_TOKEN_RE,
    LEGACY_ASSET_REF_RE,
    MODERN_ASSET_REF_RE,
    REACT_LAZY_IMPORT_RE,
    REGEX_PREFIX_CHARS,
    REGEX_PREFIX_KEYWORDS,
    STYLE_OR_TYPE_SPEC_RE,
    TOP_LEVEL_ONLY_SIDE_EFFECT_RE,
    TOP_LEVEL_SIDE_EFFECT_RE,
    _blank_html_comments,
    _extract_balanced_call_args,
    _is_ts_type_import_line,
    _is_type_only_import_stmt,
    _probe_module_with_fn,
    _scan_regex_literal_end,
    _update_brace_depth_ignoring_strings,
    extract_bare_imports,
    extract_react_lazy_idents,
    extract_replaced_asset_pairs,
    extract_sfc_scripts,
    extract_static_imports,
    is_type_only_import_or_export_stmt,
    load_tsconfig_path_aliases,
    normalize_asset_stem,
    parse_jsonc_file,
    resolve_local_module,
    resolve_tsconfig_paths_alias,
    scan_transitive_side_effects_with_reader,
    strip_comments_only,
    strip_jsonc_comments,
)

# Path regexes and UI micro-edit guards are defined in `_lib/diff_utils.py` and re-exported above.

HIGH_RISK_DIFF_RE = {
    "timer_added": re.compile(
        r"^\+(?!\+|(?:\s*(?://|/\*|\*))).*\b(?:setTimeout|setInterval)\s*\(",
        re.MULTILINE,
    ),
    "async_or_state_added": re.compile(
        r"^\+(?!\+|(?:\s*(?://|/\*|\*))).*(?:"
        r"\b(?:useEffect|useLayoutEffect|watch|watchEffect)\s*\("
        r"|(?<![.\w$])\$effect(?:\.(?:pre|root))?\s*\("
        r"|\basync\b"
        r"|\bPromise\s*\."
        r"|\bnew\s+Promise\s*(?:<[^>]*>)?\s*\("
        r"|\bfetch\s*\("
        r")",
        re.MULTILINE,
    ),
    "export_signature_changed": re.compile(
        r"^[+-](?![+-])(?!\s*(?://|/\*|\*)).*(?:"
        r"\bexport\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?(?:type|interface|function|const|class)\b"
        r"|\bexport\s*(?:\*|\{)"
        r")",
        re.MULTILINE,
    ),
}

EXPORT_CODE_LINE_RE = re.compile(
    r"(?:\bexport\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?(?:type|interface|function|const|class)\b|\bexport\s*(?:\*|\{))"
)
PURE_LITERAL_EXPORT_CONST_RE = re.compile(
    r"^\s*export\s+const\s+([A-Za-z_$][\w$]*)\s*(?::\s*([^=]+?))?\s*=(?![=>])\s*(.+?)\s*;?\s*$"
)
PURE_STRING_LITERAL_RE = re.compile(
    r'''^(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\$\n]|\$(?!\{))*`)$'''
)
PURE_NUMBER_LITERAL_RE = re.compile(
    r"^[+-]?(?:0[xX][0-9a-fA-F](?:_?[0-9a-fA-F])*|(?:\d(?:_?\d)*(?:\.\d(?:_?\d)*)?|\.\d(?:_?\d)*)(?:[eE][+-]?\d(?:_?\d)*)?)$"
)

PRE_T2_INTENT_RE = re.compile(
    r"(?:\b(?:router|routes?|code[-_\s]?split(?:ting)?|lazy|dynamic|chunk|"
    r"auth|authentication|oauth|payment|payments|pay|checkout|billing|"
    r"vite\.config|webpack|rspack|rsbuild|esbuild|next\.config|nuxt\.config|tsconfig|build|deploy|_headers|"
    r"refactor|migration|webp|avif|barrel|entry)\b|"
    r"路由|分包|懒加载|鉴权|登录|支付|构建|部署|重构|迁移|替换图片|解耦|入口|"
    r"(?:\b(?:i18n|locale)\b|国际化|多语言)\s*(?:\b(?:init|setup|config|loader|backend|fallback|routing|router|switch|refactor|migration)\b|初始化|配置|回退|路由|切换|重构|迁移)|"
    r"(?:初始化|重构|迁移|切换)\s*(?:\b(?:i18n|locale)\b|国际化|多语言|语言路由))",
    re.IGNORECASE,
)

PRE_T2_STRUCTURAL_RE = re.compile(
    r"(?:\b(?:router|routes?|code[-_\s]?split(?:ting)?|lazy|dynamic|chunk|"
    r"oauth|vite\.config|webpack|rspack|rsbuild|esbuild|next\.config|nuxt\.config|tsconfig|"
    r"build|deploy|_headers|refactor|migration|webp|avif|barrel|"
    r"init|setup|loader|backend|fallback|switch|api|fetch|request|flow|logic|middleware|guard|token|session|cookie|jwt)\b|"
    r"路由|分包|懒加载|鉴权|构建|部署|重构|迁移|替换图片|解耦|初始化|回退|切换|接口|逻辑|流程|校验|拦截)",
    re.IGNORECASE,
)

PRE_T1_INTENT_RE = re.compile(
    r"(?:\b(?:async|timer|setTimeout|setInterval|hook|useEffect|watch|watchEffect|"
    r"state|store|api|fetch|request|feature)\b|"
    r"异步|定时器|状态|请求|新功能|"
    r"(?:(?:\b(?:add|create|new|build)\b|新增|新建|实现)\s*(?:\b(?:form|modal|table)\b|表单|弹窗|列表))|"
    r"(?:(?:\b(?:form|modal|table)\b|表单|弹窗|列表)\s*(?:\b(?:validation|submit|logic|state)\b|校验|提交|逻辑|交互|分页)))",
    re.IGNORECASE,
)

PRE_COPY_OR_STYLE_ONLY_RE = re.compile(
    r"(?:文案|翻译|错别字|字体|字号|颜色|间距|边距|样式|对齐|\b(?:copy|typo|text|label|translation|padding|margin|spacing|color|font|style|css)\b)",
    re.IGNORECASE,
)

PRE_MICRO_INTENT_RE = re.compile(
    r"(?:文案|翻译|错别字|字体|字号|颜色|间距|边距|样式|对齐|微改动|小修|小改|注释|文档|改字|调样式|改颜色|改间距|改标题|按钮文字|提示语|"
    r"\b(?:copy|typo|text|label|translation|padding|margin|spacing|color|font|style|css|"
    r"micro|minor|trivial|small\s+(?:fix|tweak|change|edit)|comment|comments|docs?|readme|wording|tooltip|placeholder|aria-label)\b)",
    re.IGNORECASE,
)

PRE_STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "this", "that", "fix", "add", "update",
    "change", "modify", "src", "components", "component", "pages", "page", "index", "tsx",
    "ts", "jsx", "js", "vue", "svelte", "css", "scss", "json", "file", "files", "code",
}

def _match_domain_keywords(text: str, keywords: Sequence[str]) -> List[str]:
    if not text or not keywords:
        return []
    low = text.lower()
    hits: List[str] = []
    for kw in keywords:
        k = str(kw).strip().lower()
        if not k:
            continue
        pat = rf"(?<![a-z0-9_]){re.escape(k)}(?![a-z0-9_])"
        if re.search(pat, low):
            hits.append(k)
    return hits


def detect_repo_stack(
    repo: Path,
    skill_root: Optional[Path] = None,
    scope_files: Optional[Sequence[str]] = None,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
    diff_text: Optional[str] = None,
    clean_added_code: Optional[str] = None,
    clean_modified_code: Optional[str] = None,
) -> Dict[str, object]:
    """Detect frameworks, bundlers, test runner, monorepo structure, and 3-channel domain packs."""
    eff_skill_root = skill_root if skill_root is not None else SKILL_ROOT
    use_r = reader is not None and (reader.audit_mode or (ref is not None and ref != "WORKTREE"))
    packages = _collect_workspace_packages(repo, reader=reader, ref=ref)
    pm = detect_package_manager(repo, reader=reader, ref=ref)

    all_deps: Set[str] = set()
    for p in packages:
        all_deps.update(str(d) for d in (p.get("deps") or []))

    if use_r and reader is not None:
        has_pnpm_ws = reader.exists("pnpm-workspace.yaml", ref)
        root_pkg_data = reader.read_json("package.json", ref)
    else:
        has_pnpm_ws = (repo / "pnpm-workspace.yaml").is_file()
        root_pkg_data = _read_json_safe(repo / "package.json")

    is_monorepo = (
        len(packages) > 1
        or has_pnpm_ws
        or bool(root_pkg_data.get("workspaces"))
    )

    root_pkgs = [p for p in packages if p["rel_dir"] == "."]
    root_deps: Set[str] = set()
    for rp in root_pkgs:
        root_deps.update(str(d) for d in (rp.get("deps") or []))

    scoped_pkgs: List[Dict[str, object]] = list(packages)
    scoped_sub_dirs: List[str] = []
    is_subpkg_scoped = False
    clean_scope_files = [
        _strip_dot_slash(f)
        for f in (scope_files or ())
        if f and not is_internal_gate_path(f) and not is_lockfile_path(f)
    ]
    if is_monorepo and clean_scope_files:
        touched_dirs: Set[str] = set()
        for sf in clean_scope_files:
            touched_dirs.add(_resolve_file_package_dir(sf, packages))
        sub_dirs = sorted(d for d in touched_dirs if d != ".")
        if sub_dirs and "." not in touched_dirs:
            matched_sub = [p for p in packages if p["rel_dir"] in sub_dirs]
            if matched_sub:
                scoped_pkgs = matched_sub
                scoped_sub_dirs = sub_dirs
                is_subpkg_scoped = True

    active_deps: Set[str] = set()
    for p in scoped_pkgs:
        active_deps.update(str(d) for d in (p.get("deps") or []))
    tooling_deps: Set[str] = (active_deps | root_deps) if is_subpkg_scoped else all_deps

    tags: Set[str] = set()

    def _has_config(prefix: str, pkgs_to_scan: Sequence[Dict[str, object]]) -> bool:
        for p_info in pkgs_to_scan or [{"rel_dir": "."}]:
            rd = str(p_info["rel_dir"])
            if use_r and reader is not None:
                pat = f"{prefix}.*" if rd in ("", ".") else f"{rd}/{prefix}.*"
                if reader.glob_paths(pat, ref):
                    return True
            else:
                d = repo if rd in ("", ".") else (repo / rd)
                if any(d.glob(f"{prefix}.*")):
                    return True
        return False

    def _has_file(rel_name: str, pkgs_to_scan: Sequence[Dict[str, object]]) -> bool:
        for p_info in pkgs_to_scan or [{"rel_dir": "."}]:
            rd = str(p_info["rel_dir"])
            if use_r and reader is not None:
                target = rel_name if rd in ("", ".") else f"{rd}/{rel_name}"
                if reader.exists(target, ref):
                    return True
            else:
                d = repo if rd in ("", ".") else (repo / rd)
                if (d / rel_name).is_file():
                    return True
        return False

    fw_deps = active_deps if is_subpkg_scoped else all_deps
    if "react" in fw_deps or "react-dom" in fw_deps or "@vitejs/plugin-react" in fw_deps:
        tags.add("react")
    if "vue" in fw_deps or "nuxt" in fw_deps or "@vitejs/plugin-vue" in fw_deps:
        tags.add("vue")
    if "svelte" in fw_deps or "@sveltejs/kit" in fw_deps:
        tags.add("svelte")
    if "@angular/core" in fw_deps or "@angular/cli" in fw_deps or _has_file("angular.json", scoped_pkgs):
        tags.add("angular")
    if "next" in fw_deps or _has_config("next.config", scoped_pkgs):
        tags.add("nextjs")
        tags.add("react")
    if "nuxt" in fw_deps or _has_config("nuxt.config", scoped_pkgs):
        tags.add("nuxt")
        tags.add("vue")

    if "vite" in fw_deps or _has_config("vite.config", scoped_pkgs):
        tags.add("vite")
    if (
        "webpack" in fw_deps
        or _has_config("webpack.config", scoped_pkgs)
        or _has_config("config-overrides", scoped_pkgs)
        or _has_config("craco.config", scoped_pkgs)
    ):
        tags.add("webpack")
    if (
        "@rspack/core" in fw_deps
        or "@rspack/cli" in fw_deps
        or "@rsbuild/core" in fw_deps
        or _has_config("rspack.config", scoped_pkgs)
        or _has_config("rsbuild.config", scoped_pkgs)
    ):
        tags.add("rspack")
    if "esbuild" in fw_deps or _has_config("esbuild.config", scoped_pkgs):
        tags.add("esbuild")
    if is_subpkg_scoped and not (tags & {"vite", "webpack", "rspack", "esbuild"}):
        if "vite" in root_deps or _has_config("vite.config", root_pkgs):
            tags.add("vite")
        if (
            "webpack" in root_deps
            or _has_config("webpack.config", root_pkgs)
            or _has_config("config-overrides", root_pkgs)
            or _has_config("craco.config", root_pkgs)
        ):
            tags.add("webpack")
        if (
            "@rspack/core" in root_deps
            or "@rspack/cli" in root_deps
            or "@rsbuild/core" in root_deps
            or _has_config("rspack.config", root_pkgs)
            or _has_config("rsbuild.config", root_pkgs)
        ):
            tags.add("rspack")
        if "esbuild" in root_deps or _has_config("esbuild.config", root_pkgs):
            tags.add("esbuild")

    tooling_pkgs = (scoped_pkgs + root_pkgs) if is_subpkg_scoped else scoped_pkgs
    if "vitest" in tooling_deps or _has_config("vitest.config", tooling_pkgs):
        tags.add("vitest")
    if "jest" in tooling_deps or "ts-jest" in tooling_deps or _has_config("jest.config", tooling_pkgs):
        tags.add("jest")
    if "typescript" in tooling_deps or any(p["has_tsconfig"] for p in tooling_pkgs):
        tags.add("typescript")

    for dep in tooling_deps:
        mapped = DEP_TO_EXTRA_STACK_TAG.get(dep.strip().lower())
        if mapped:
            tags.add(mapped)

    backend_deps = {
        "express", "fastify", "koa", "hono", "@nestjs/core",
        "@prisma/client", "prisma", "pg", "postgres", "mysql2",
        "drizzle-orm", "typeorm", "ioredis", "redis", "bullmq",
        "better-sqlite3", "sqlite3",
    }
    if (fw_deps & backend_deps) or _has_file("prisma/schema.prisma", scoped_pkgs):
        tags.add("node-backend")

    if not (tags & {"react", "vue", "svelte", "angular"}):
        if is_subpkg_scoped:
            for sf in clean_scope_files:
                suf = Path(sf).suffix.lower()
                if suf == ".vue":
                    tags.add("vue")
                elif suf == ".svelte":
                    tags.add("svelte")
                elif suf in (".tsx", ".jsx"):
                    tags.add("react")
        else:
            for ext, tag in ((".vue", "vue"), (".svelte", "svelte"), (".tsx", "react"), (".jsx", "react")):
                if use_r and reader is not None:
                    if reader.glob_paths(f"src/**/*{ext}", ref):
                        tags.add(tag)
                elif any(True for _ in repo.glob(f"src/**/*{ext}")):
                    tags.add(tag)
    if "typescript" not in tags:
        if is_subpkg_scoped:
            if any(Path(sf).suffix.lower() in (".ts", ".tsx") for sf in clean_scope_files):
                tags.add("typescript")
        elif use_r and reader is not None:
            if reader.glob_paths("src/**/*.ts", ref) or reader.glob_paths("src/**/*.tsx", ref):
                tags.add("typescript")
        elif any(True for _ in repo.glob("src/**/*.ts")) or any(True for _ in repo.glob("src/**/*.tsx")):
            tags.add("typescript")

    # 3-channel declarative domain sniffing:
    # Channel 1: package.json deps (source="deps"; NEVER escalates T2_TARGETED!)
    # Channel 2: comment-stripped modified code keywords (source="modified_file_keywords"; >=1 strong OR >=2 regular)
    # Channel 3: repo config extra_stack_tags
    matched_domains: List[Dict[str, object]] = []
    diff_matched_domains: List[str] = []
    irreversible_calls: List[str] = []
    domain_deps = active_deps if is_subpkg_scoped else all_deps
    kw_corpus = "\n".join(x for x in (clean_modified_code, clean_added_code) if x)
    if not kw_corpus and diff_text:
        kw_corpus = strip_comments_only(diff_text)

    cfg_pkg_dirs = [str(p["rel_dir"]) for p in scoped_pkgs if str(p.get("rel_dir", ".")) != "."]
    extra_cfg_tags = read_config_extra_stack_tags(repo, cfg_pkg_dirs, reader=reader, ref=ref)

    for dpack in discover_domain_packs(eff_skill_root):
        dom = str(dpack["domain"])
        dep_list = [str(d) for d in (dpack.get("detect_deps") or [])]
        dep_hits = [dep for dep in dep_list if dep in domain_deps]

        strong_kws = [str(k) for k in (dpack.get("detect_strong_keywords") or [])]
        reg_kws = [str(k) for k in (dpack.get("detect_keywords") or [])]
        strong_hits = _match_domain_keywords(kw_corpus, strong_kws)
        reg_hits = _match_domain_keywords(kw_corpus, reg_kws)
        kw_triggered = bool(strong_hits) or (len(set(reg_hits)) >= 2)
        cfg_triggered = dom in extra_cfg_tags

        if kw_triggered:
            tags.add(dom)
            diff_matched_domains.append(dom)
            matched_domains.append({
                "domain": dom,
                "pack_path": dpack["pack_path"],
                "source": "modified_file_keywords",
                "hits": sorted(set(strong_hits + reg_hits))[:6],
            })
            irreversible_calls.extend(str(c) for c in (dpack.get("irreversible_calls") or []))
        elif dep_hits or cfg_triggered:
            tags.add(dom)
            matched_domains.append({
                "domain": dom,
                "pack_path": dpack["pack_path"],
                "source": "deps" if dep_hits else "config",
                "hits": dep_hits[:6] if dep_hits else [dom],
            })
            irreversible_calls.extend(str(c) for c in (dpack.get("irreversible_calls") or []))

    tags.update(extra_cfg_tags)
    irreversible_calls.extend(read_config_irreversible_calls(repo, cfg_pkg_dirs, reader=reader, ref=ref))
    error_boundary_components = read_config_error_boundary_components(repo, cfg_pkg_dirs, reader=reader, ref=ref)

    primary_scripts = scoped_pkgs[0]["scripts"] if (is_subpkg_scoped and scoped_pkgs) else (packages[0]["scripts"] if packages else {})
    test_script = str(primary_scripts.get("test") or primary_scripts.get("test:unit") or "") if isinstance(primary_scripts, dict) else ""
    pm_exec = _pm_exec_prefix(pm)
    if "vitest" in tags or "vitest" in test_script:
        test_runner = "vitest"
        recommended_test_cmd = f"{pm_exec} vitest run"
    elif "jest" in tags or "jest" in test_script:
        test_runner = "jest"
        recommended_test_cmd = f"CI=true {pm_exec} jest --watchAll=false"
    elif test_script:
        test_runner = "script"
        recommended_test_cmd = f"{pm} test"
    else:
        test_runner = "none"
        recommended_test_cmd = ""

    return {
        "package_manager": pm,
        "is_monorepo": is_monorepo,
        "packages": packages,
        "scoped_packages": scoped_sub_dirs,
        "stack_tags": sorted(tags),
        "matched_domains": matched_domains,
        "diff_matched_domains": sorted(set(diff_matched_domains)),
        "irreversible_calls": sorted(set(irreversible_calls)),
        "error_boundary_components": error_boundary_components,
        "test_runner": test_runner,
        "recommended_test_cmd": recommended_test_cmd,
    }


def is_sensitive_path(rel_path: str) -> bool:
    norm = _strip_dot_slash(rel_path)
    if is_test_file(norm) or is_internal_gate_path(norm):
        return False
    return bool(SENSITIVE_PATH_RE.search(norm))


def _resolve_local_module_quick(
    repo: Path,
    importer_rel: str,
    spec: str,
    base_ref: Optional[str],
    cache: Dict[str, Optional[str]],
    aliases: Optional[Sequence[Tuple[str, str, str]]] = None,
    *,
    reader: Optional[RepoReader] = None,
    audit_mode: bool = False,
) -> Optional[str]:
    read_fn = _make_cached_module_reader(repo, base_ref, cache, reader=reader, audit_mode=audit_mode)
    return resolve_local_module(importer_rel, spec, lambda cand: read_fn(cand) is not None, aliases=aliases)


def _module_has_top_level_side_effect(
    repo: Path,
    start_rel: str,
    base_ref: Optional[str],
    cache: Dict[str, Optional[str]],
    aliases: Optional[Sequence[Tuple[str, str, str]]] = None,
    max_depth: int = 4,
    *,
    reader: Optional[RepoReader] = None,
    audit_mode: bool = False,
) -> bool:
    read_fn = _make_cached_module_reader(repo, base_ref, cache, reader=reader, audit_mode=audit_mode)
    return bool(scan_transitive_side_effects_with_reader(start_rel, read_fn, aliases=aliases, max_depth=max_depth))


def _parse_pure_literal_export_const(line: str) -> Optional[Tuple[str, str, str]]:
    """Parse a single-line pure scalar literal `export const NAME[: Type] = <string|number|boolean>`.

    Returns `(ident, normalized_type_annotation, literal_kind)` if and only if the statement is a
    pure single-line scalar literal constant export (no `as const`, no template `${...}`, no arrow
    function, no object/array/call expression). Returns None otherwise.
    """
    cleaned = strip_comments_only(line).strip()
    if not cleaned:
        return None
    m = PURE_LITERAL_EXPORT_CONST_RE.match(cleaned)
    if not m:
        return None
    ident = m.group(1)
    norm_type = re.sub(r"\s+", " ", (m.group(2) or "").strip())
    rhs = m.group(3).strip()
    if not rhs:
        return None
    if rhs in ("true", "false"):
        return ident, norm_type, "boolean"
    if PURE_STRING_LITERAL_RE.match(rhs):
        return ident, norm_type, "string"
    if PURE_NUMBER_LITERAL_RE.match(rhs):
        return ident, norm_type, "number"
    return None


def _detect_export_signature_changed(diff_text: str) -> bool:
    """Return True if `diff_text` modifies any export signature/contract.

    Single-line pure scalar literal constant edits (e.g. `export const TITLE = "旧"` ->
    `export const TITLE = "新"`) where identifier name, type annotation, and literal kind
    (string/number/boolean) are unchanged do NOT count as breaking signature changes.
    Functions, classes, interfaces, types, arrow functions, `export {`, `export *`,
    `as const`, and added/deleted/renamed exports strictly return True.
    """
    if not diff_text or not HIGH_RISK_DIFF_RE["export_signature_changed"].search(diff_text):
        return False

    chunks = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)
    for chunk in chunks:
        if not chunk.strip():
            continue
        removed_lits: Counter = Counter()
        added_lits: Counter = Counter()
        for raw in chunk.splitlines():
            if raw.startswith("---") or raw.startswith("+++") or raw.startswith("diff --git ") or raw.startswith("@@ "):
                continue
            if not (raw.startswith("+") or raw.startswith("-")):
                continue
            body = raw[1:]
            stripped_body = strip_comments_only(body)
            if not EXPORT_CODE_LINE_RE.search(stripped_body):
                continue
            parsed = _parse_pure_literal_export_const(body)
            if parsed is None:
                return True
            if raw.startswith("-"):
                removed_lits[parsed] += 1
            else:
                added_lits[parsed] += 1
        if removed_lits != added_lits:
            return True
    return False


def _detect_code_splitting_in_diff(
    diff_text: str,
    repo: Optional[Path] = None,
    *,
    reader: Optional[RepoReader] = None,
    cur_ref: Optional[str] = None,
    audit_mode: bool = False,
) -> bool:
    """Detect genuine code splitting / dynamic import in added diff lines."""
    extra_lazy_helpers = read_config_lazy_helpers(repo, reader=reader, ref=cur_ref) if repo is not None else []
    extra_helper_pat = (
        "|" + "|".join(rf"(?<![.\w$]){re.escape(h)}\s*\(" for h in extra_lazy_helpers)
        if extra_lazy_helpers
        else ""
    )
    always_split_re = re.compile(
        r"(?:(?<![.\w$])React\.lazy\s*\(|(?<![.\w$])lazyRetry\s*\(|\bdefineAsyncComponent\s*\(|['\"]next/dynamic['\"]"
        + extra_helper_pat
        + r")"
    )
    dyn_re = re.compile(r"(?<![.\w$])import\s*\(")
    bare_lazy_re = re.compile(r"(?<![.\w$])lazy\s*\(")

    chunks = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)
    for chunk in chunks:
        if not chunk.strip():
            continue
        rel_path = ""
        first_line = chunk.splitlines()[0]
        if first_line.startswith("diff --git "):
            m_f = re.search(r" b/(.+)$", first_line)
            if m_f:
                rel_path = m_f.group(1).strip()

        added_lines: List[str] = []
        non_removed_lines: List[str] = []
        for raw in chunk.splitlines():
            if raw.startswith("diff --git ") or raw.startswith("+++") or raw.startswith("---") or raw.startswith("@@ "):
                continue
            if raw.startswith("+"):
                added_lines.append(raw[1:])
                non_removed_lines.append(raw[1:])
            elif not raw.startswith("-"):
                non_removed_lines.append(raw[1:] if raw.startswith(" ") else raw)

        if not added_lines:
            continue

        added_clean = strip_comments_only("\n".join(added_lines))
        for code in added_clean.splitlines():
            if not code.strip():
                continue
            if always_split_re.search(code):
                return True
            if dyn_re.search(code) and not _is_ts_type_import_line(code):
                return True

        file_text = ""
        if repo is not None and rel_path:
            if reader is not None:
                file_text = _read_module_text(repo, rel_path, cur_ref, reader=reader, audit_mode=audit_mode) or ""
            else:
                file_text = _read_module_text(repo, rel_path, cur_ref if audit_mode else None, audit_mode=audit_mode) or ""
        context_clean = strip_comments_only(file_text) if file_text else strip_comments_only("\n".join(non_removed_lines))
        react_lazy_idents = extract_react_lazy_idents(context_clean)

        if react_lazy_idents:
            ident_pat = "|".join(re.escape(i) for i in sorted(react_lazy_idents))
            if re.search(rf"(?<![.\w$])(?:{ident_pat})\s*\(", added_clean):
                return True

        for m_lz in bare_lazy_re.finditer(added_clean):
            open_pos = added_clean.find("(", m_lz.start())
            arg_body = _extract_balanced_call_args(added_clean, open_pos)
            if arg_body and dyn_re.search(arg_body) and not _is_ts_type_import_line(arg_body):
                return True
    return False


def _detect_risky_deleted_imports(
    diff_text: str,
    repo: Optional[Path] = None,
    base_ref: Optional[str] = None,
    cur_ref: Optional[str] = "WORKTREE",
    *,
    reader: Optional[RepoReader] = None,
    audit_mode: bool = False,
) -> bool:
    """Detect removed non-type static imports that actually drop top-level side effects."""
    file_chunks = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)
    mod_cache: Dict[str, Optional[str]] = {}
    aliases = load_tsconfig_path_aliases(repo, reader=reader, ref=cur_ref) if repo is not None else []
    eff_audit = audit_mode or (reader is not None and reader.audit_mode)
    for chunk in file_chunks:
        if not chunk.strip():
            continue
        importer_rel = ""
        first_line = chunk.splitlines()[0]
        if first_line.startswith("diff --git "):
            m_f = re.search(r" b/(.+)$", first_line)
            if m_f:
                importer_rel = m_f.group(1).strip()

        if (
            repo is not None
            and base_ref
            and base_ref != EMPTY_TREE_SHA
            and importer_rel
            and Path(importer_rel).suffix.lower() in CODE_EXTS
        ):
            raw_base = reader.read(base_ref, importer_rel) if reader is not None else _read_ref_text(repo, importer_rel, base_ref)
            if raw_base is not None:
                raw_cur = (
                    (reader.read(cur_ref, importer_rel) or "")
                    if reader is not None
                    else (_read_ref_text(repo, importer_rel, cur_ref) or "")
                )
                is_sfc = Path(importer_rel).suffix.lower() in (".vue", ".svelte")
                script_base = extract_sfc_scripts(raw_base) if is_sfc else raw_base
                script_cur = extract_sfc_scripts(raw_cur) if (is_sfc and raw_cur) else raw_cur
                base_all = extract_static_imports(script_base)
                cur_all = extract_static_imports(script_cur)
                removed_all = sorted(base_all - cur_all)
                removed_bare = extract_bare_imports(script_base) - extract_bare_imports(script_cur)

                for spec in sorted(removed_bare):
                    if spec and spec not in cur_all and not STYLE_OR_TYPE_SPEC_RE.search(spec):
                        return True

                for spec in removed_all:
                    if not spec or STYLE_OR_TYPE_SPEC_RE.search(spec):
                        continue
                    is_local = (
                        spec.startswith(".")
                        or spec.startswith("@/")
                        or spec.startswith("~/")
                        or resolve_tsconfig_paths_alias(importer_rel, spec, aliases) is not None
                    )
                    if not is_local:
                        continue
                    resolved = _resolve_local_module_quick(
                        repo, importer_rel, spec, base_ref, mod_cache, aliases=aliases, reader=reader, audit_mode=eff_audit
                    )
                    if resolved and _module_has_top_level_side_effect(
                        repo, resolved, base_ref, mod_cache, aliases=aliases, max_depth=4, reader=reader, audit_mode=eff_audit
                    ):
                        return True
                continue

        added_lines: List[str] = []
        removed_blocks: List[List[str]] = []
        cur_rem: List[str] = []

        for raw in chunk.splitlines():
            if raw.startswith("+") and not raw.startswith("+++"):
                if cur_rem:
                    removed_blocks.append(cur_rem)
                    cur_rem = []
                added_lines.append(raw[1:])
            elif raw.startswith("-") and not raw.startswith("---"):
                cur_rem.append(raw[1:])
            else:
                if cur_rem:
                    removed_blocks.append(cur_rem)
                    cur_rem = []
        if cur_rem:
            removed_blocks.append(cur_rem)

        added_clean = strip_comments_only("\n".join(added_lines)) if added_lines else ""
        added_specs: Set[str] = extract_static_imports(added_clean) if added_clean else set()

        for block in removed_blocks:
            block_text = "\n".join(block)
            cleaned = strip_comments_only(block_text)

            for m in BARE_IMPORT_RE.finditer(cleaned):
                spec = m.group(1).strip()
                if not spec or spec in added_specs or STYLE_OR_TYPE_SPEC_RE.search(spec):
                    continue
                return True

            if repo is None:
                continue
            for m in IMPORT_FROM_RE.finditer(cleaned):
                stmt = m.group(1)
                spec = m.group(2).strip()
                if is_type_only_import_or_export_stmt(stmt):
                    continue
                if not spec or spec in added_specs or STYLE_OR_TYPE_SPEC_RE.search(spec):
                    continue
                is_local = (
                    spec.startswith(".")
                    or spec.startswith("@/")
                    or spec.startswith("~/")
                    or resolve_tsconfig_paths_alias(importer_rel, spec, aliases) is not None
                )
                if not is_local:
                    continue
                resolved = _resolve_local_module_quick(
                    repo, importer_rel, spec, base_ref, mod_cache, aliases=aliases, reader=reader, audit_mode=eff_audit
                )
                if resolved and _module_has_top_level_side_effect(
                    repo, resolved, base_ref, mod_cache, aliases=aliases, max_depth=4, reader=reader, audit_mode=eff_audit
                ):
                    return True
    return False


def _detect_asset_replacement_in_diff(diff_text: str) -> bool:
    rem_lines: List[str] = []
    add_lines: List[str] = []
    for line in diff_text.splitlines():
        if line.startswith("-") and not line.startswith("---"):
            rem_lines.append(line[1:])
        elif line.startswith("+") and not line.startswith("+++"):
            add_lines.append(line[1:])
    if not rem_lines or not add_lines:
        return False
    return bool(extract_replaced_asset_pairs("\n".join(rem_lines), "\n".join(add_lines)))


def _normalize_planned_files(planned_files: Optional[Sequence[str]]) -> List[str]:
    out: List[str] = []
    for raw in planned_files or []:
        for part in str(raw).split(","):
            tok = part.strip().replace("\\", "/").lstrip("./")
            if tok and tok not in out:
                out.append(tok)
    return out


def _extract_pre_keywords(planned_files: Sequence[str], intent: str) -> List[str]:
    kws: List[str] = []
    seen: Set[str] = set()

    def _add(tok: str) -> None:
        t = tok.strip()
        if not t or len(t) < 2:
            return
        low = t.lower()
        if low in PRE_STOPWORDS or low in seen:
            return
        seen.add(low)
        kws.append(t)

    if intent:
        for tok in re.findall(r"[A-Za-z0-9_./-]+|[\u4e00-\u9fff]{2,}", intent):
            _add(tok)
    for pf in planned_files:
        p = Path(pf)
        stem = p.stem
        if stem.lower() != "index":
            _add(stem)
        if p.parent.name and p.parent.name not in (".", "src", "apps", "packages", "libs", "web"):
            _add(p.parent.name)
    return kws[:5]


def _shell_arg(val: str) -> str:
    if val.startswith("<") and val.endswith(">"):
        return val
    return shlex.quote(val)


def _build_pre_postmortem_cmd(
    repo: Path,
    stack_info: Dict[str, object],
    planned_files: Sequence[str],
    intent: str,
    is_git_repo_flag: bool,
    phase: str = "pre",
) -> Tuple[Optional[str], Optional[str]]:
    """Return (runnable_cmd, query_template). Never emits literal placeholder TOPIC_KEYWORD."""
    kws = _extract_pre_keywords(planned_files, intent)
    tags = [str(t) for t in stack_info.get("stack_tags", [])]
    has_repo_ctx = is_git_repo_flag or (repo / "package.json").is_file()
    matcher_path = shlex.quote(str(Path(__file__).resolve().parent / "match_postmortems.py"))
    parts = ["python3", matcher_path]
    if has_repo_ctx:
        parts.extend(["--repo", shlex.quote(str(repo))])
        if phase == "pre":
            parts.append("--no-git")
        if tags and (phase == "pre" or stack_info.get("scoped_packages")):
            parts.extend(["--stack", shlex.quote(",".join(tags))])
    else:
        parts.append("--no-git")
        if tags:
            parts.extend(["--stack", shlex.quote(",".join(tags))])
    if planned_files:
        parts.append("--files")
        parts.extend(_shell_arg(f) for f in planned_files[:5])
    if kws:
        parts.append("--keywords")
        parts.extend(_shell_arg(k) for k in kws)
    elif not planned_files and phase == "pre":
        template_parts = list(parts) + ["--keywords", "<topic>", "--top", "3"]
        return None, " ".join(template_parts)
    parts.extend(["--top", "3"])
    return " ".join(parts), None


# _is_auth_payment_ui_component_only, _mask_ui_copy_and_style, _is_pure_ui_text_or_css_line,
# _is_micro_copy_or_style_only_chunk, and split_diff_chunks_by_file are re-exported from _lib/diff_utils.py.
_split_diff_chunks_by_file = split_diff_chunks_by_file


def classify_pre_tier(
    planned_files: Sequence[str],
    intent: str = "",
    override_tier: str = "auto",
    *,
    repo: Optional[Path] = None,
    packages: Optional[Sequence[Dict[str, object]]] = None,
) -> Dict[str, object]:
    """Pre-write risk estimation before any git diff exists (solves clean-repo 0-diff paradox)."""
    pfiles = _normalize_planned_files(planned_files)
    intent_clean = (intent or "").strip()

    code_files = [
        f for f in pfiles
        if Path(f).suffix.lower() in CODE_EXTS and not is_test_file(f) and not is_internal_gate_path(f)
    ]
    t2_reasons: List[str] = []
    t1_reasons: List[str] = []

    if len(code_files) > 12:
        t2_reasons.append(f"planned_large_scope ({len(code_files)} non-test code files > 12)")

    is_explicit_copy_style_intent = bool(
        intent_clean
        and PRE_COPY_OR_STYLE_ONLY_RE.search(intent_clean)
        and not PRE_T2_STRUCTURAL_RE.search(intent_clean)
        and not PRE_T1_INTENT_RE.search(intent_clean)
    )
    sensitive_hits = [
        f for f in pfiles
        if is_sensitive_path(f)
        and not (is_explicit_copy_style_intent and len(code_files) <= 3 and _is_auth_payment_ui_component_only(f))
    ]
    if sensitive_hits:
        t2_reasons.append(f"planned_sensitive_path ({', '.join(sensitive_hits[:3])})")

    if repo is not None and pfiles:
        non_test_pfiles = [
            f for f in pfiles
            if not is_test_file(f) and not is_internal_gate_path(f) and not is_lockfile_path(f)
        ]
        if non_test_pfiles:
            shared_pkgs, downstream_pkgs = find_touched_shared_packages(repo, non_test_pfiles, packages=packages)
            if shared_pkgs:
                ds_hint = f" -> {', '.join(downstream_pkgs[:3])}" if downstream_pkgs else ""
                t1_reasons.append(f"planned_shared_workspace_package ({', '.join(shared_pkgs[:3])}{ds_hint})")

    if intent_clean:
        m_t2 = PRE_T2_INTENT_RE.findall(intent_clean)
        if m_t2 and not (
            PRE_COPY_OR_STYLE_ONLY_RE.search(intent_clean)
            and not PRE_T2_STRUCTURAL_RE.search(intent_clean)
        ):
            t2_reasons.append(f"planned_high_risk_intent ({', '.join(dict.fromkeys(x.lower() for x in m_t2[:3]))})")
        m_t1 = PRE_T1_INTENT_RE.findall(intent_clean)
        if m_t1 and not (
            PRE_COPY_OR_STYLE_ONLY_RE.search(intent_clean)
            and not re.search(
                r"(?:\b(?:async|timer|setTimeout|setInterval|hook|useEffect|watch|state|store|api|fetch|request|feature)\b|异步|定时器|状态|请求|新功能)",
                intent_clean,
                re.IGNORECASE,
            )
        ):
            t1_reasons.append(f"planned_async_or_feature_intent ({', '.join(dict.fromkeys(x.lower() for x in m_t1[:3]))})")

    if len(code_files) > 3:
        t1_reasons.append(f"planned_code_files ({len(code_files)} > 3)")

    all_non_code_planned = bool(pfiles) and len(code_files) == 0
    explicit_micro_intent = bool(intent_clean) and bool(PRE_MICRO_INTENT_RE.search(intent_clean))

    if override_tier in ("T0", "T1", "T2"):
        tier = override_tier
        reasons = [f"manual_override={override_tier}"] + t2_reasons + t1_reasons
    elif not pfiles and not intent_clean:
        tier = "PRE"
        reasons = [
            "pre_write_clean_repo (0 diff yet; pass --planned-files / --intent to pre-estimate T0/T1/T2)"
        ]
    elif t2_reasons:
        tier = "T2"
        reasons = t2_reasons
    elif t1_reasons:
        tier = "T1"
        reasons = t1_reasons
    elif all_non_code_planned or explicit_micro_intent:
        tier = "T0"
        if all_non_code_planned:
            reasons = [f"planned_non_code_micro_change (style/doc/test only, files={len(pfiles)})"]
        else:
            reasons = [f"planned_micro_change (explicit micro/copy/style intent, code_files={len(code_files)})"]
    else:
        tier = "PRE"
        reasons = [
            f"pre_write_unconfirmed_micro (code_files={len(code_files)}; specify micro/copy/style --intent for T0 fast-lane or confirm final tier after edit)"
        ]

    actions_map = {
        "PRE": [
            "Read references/core-universal.md + all recommended stack/domain packs before coding",
            "Query Top-3 historical postmortems (run pre_postmortem_cmd, or replace <topic> in pre_postmortem_template) before implementing",
            "Use --mid --file <path> on high-risk edits, then run run_pr_gate.py after changes to confirm final T0/T1/T2",
        ],
        "T0": [
            "Read references/core-universal.md + matched framework pack",
            "After editing: run fast L1 static check directly (run_pr_gate.py --repo <repo>, <2s; add --run-repo-checks if output tier rises to T1/T2)",
        ],
        "T1": [
            "Read references/core-universal.md + matched stack packs + run pre_postmortem_cmd for Top-3 postmortems",
            "After editing: L1 + --run-repo-checks (check:*/lint/typecheck) + diff_full_tests.py --generate-base",
        ],
        "T2": [
            "Read references/core-universal.md + matched stack/bundler/testing/domain packs + run pre_postmortem_cmd for Top-3 postmortems",
            "Use --mid --file <path> during high-risk edits; after editing run run_pr_gate.py --repo <repo> --run-repo-checks --strict-degraded + diff_full_tests.py --generate-base + build + L2 + 3-state browser check",
        ],
    }

    return {
        "tier": tier,
        "reasons": reasons,
        "code_file_count": len(code_files),
        "total_changed_files": len(pfiles),
        "loc_changed": 0,
        "recommended_actions": actions_map[tier],
    }


def _filter_non_test_diff(diff_text: str, generated_globs: Sequence[str] = ()) -> str:
    """Return unified diff containing ONLY non-test, non-generated, non-.code-guard/.pr-gate file chunks."""
    if not diff_text:
        return ""
    file_chunks = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)
    kept: List[str] = []
    has_git_headers = False
    for chunk in file_chunks:
        if not chunk.strip():
            continue
        if chunk.startswith("diff --git "):
            has_git_headers = True
            first_line = chunk.splitlines()[0]
            m = re.search(r" b/(.+)$", first_line)
            rel_path = _strip_dot_slash(m.group(1).strip()) if m else ""
            if rel_path and (
                is_test_file(rel_path)
                or is_internal_gate_path(rel_path)
                or is_generated_file(rel_path, generated_globs)
            ):
                continue
        kept.append(chunk)
    return "".join(kept) if has_git_headers else diff_text


def classify_tier(
    changed_files: List[str],
    diff_text: str,
    override_tier: str = "auto",
    *,
    repo: Optional[Path] = None,
    base_ref: Optional[str] = None,
    cur_ref: Optional[str] = "WORKTREE",
    packages: Optional[Sequence[Dict[str, object]]] = None,
    reader: Optional[RepoReader] = None,
    audit_mode: bool = False,
    generated_globs: Sequence[str] = (),
    rename_only_stats: Optional[Dict[str, object]] = None,
) -> Dict[str, object]:
    """Classify PR risk objectively into T0 (fast lane), T1 (standard), or T2 (high risk)."""
    non_test_files = [
        f for f in changed_files
        if not is_test_file(f)
        and not is_internal_gate_path(f)
        and not is_lockfile_path(f)
        and not is_generated_file(f, generated_globs)
    ]
    code_files = [
        f for f in non_test_files
        if Path(f).suffix.lower() in CODE_EXTS
    ]
    prod_diff = _filter_non_test_diff(diff_text, generated_globs=generated_globs)
    chunks_by_file = _split_diff_chunks_by_file(prod_diff)
    loc_changed = sum(
        1
        for line in prod_diff.splitlines()
        if (line.startswith("+") and not line.startswith("+++"))
        or (line.startswith("-") and not line.startswith("---"))
    )

    t2_reasons: List[str] = []
    t1_reasons: List[str] = []

    is_pure_rename = bool(
        isinstance(rename_only_stats, dict)
        and rename_only_stats.get("is_rename_only")
        and int(rename_only_stats.get("non_import_logic_loc", 0)) == 0  # type: ignore[arg-type]
        and not rename_only_stats.get("touched_sensitive_or_entry")
    )

    if len(code_files) > 12 and not is_pure_rename:
        t2_reasons.append(f"large_scope ({len(code_files)} non-test code files > 12)")
    if loc_changed > 1000 and not is_pure_rename:
        t2_reasons.append(f"large_scope_loc ({loc_changed} non-test LOC > 1000)")

    sensitive_hits: List[str] = []
    for f in non_test_files:
        if not is_sensitive_path(f):
            continue
        norm_f = _strip_dot_slash(f)
        if (
            loc_changed <= 15
            and _is_auth_payment_ui_component_only(norm_f)
            and norm_f in chunks_by_file
            and _is_micro_copy_or_style_only_chunk(chunks_by_file[norm_f], max_lines=15)
        ):
            continue
        sensitive_hits.append(f)
    if sensitive_hits:
        t2_reasons.append(f"sensitive_path ({', '.join(sensitive_hits[:3])})")

    if _detect_code_splitting_in_diff(prod_diff, repo=repo, reader=reader, cur_ref=cur_ref, audit_mode=audit_mode):
        t2_reasons.append("code_splitting_or_dynamic_import")

    if _detect_risky_deleted_imports(
        prod_diff, repo=repo, base_ref=base_ref, cur_ref=cur_ref, reader=reader, audit_mode=audit_mode
    ):
        t2_reasons.append("deleted_side_effect_import")

    if _detect_asset_replacement_in_diff(prod_diff):
        t2_reasons.append("static_asset_replacement")

    has_export_sig_change = _detect_export_signature_changed(prod_diff)
    if repo is not None and non_test_files:
        shared_pkgs, downstream_pkgs = find_touched_shared_packages(
            repo, non_test_files, packages=packages, reader=reader, ref=cur_ref
        )
        if shared_pkgs:
            shared_prefixes = tuple(sp.rstrip("/") + "/" for sp in shared_pkgs)
            shared_files = [
                f for f in non_test_files
                if _strip_dot_slash(f).startswith(shared_prefixes)
            ]
            shared_diff = "\n".join(
                chunks_by_file[_strip_dot_slash(f)]
                for f in shared_files
                if _strip_dot_slash(f) in chunks_by_file
            )
            shared_contract_change = (
                _detect_export_signature_changed(shared_diff)
                or any(BUILD_CONFIG_PATH_RE.search(f) for f in shared_files)
            )
            ds_hint = f" -> {', '.join(downstream_pkgs[:3])}" if downstream_pkgs else ""
            if shared_contract_change:
                t2_reasons.append(f"shared_workspace_package_contract_change ({', '.join(shared_pkgs[:3])}{ds_hint})")
            else:
                t1_reasons.append(f"shared_workspace_package ({', '.join(shared_pkgs[:3])}{ds_hint})")

    if HIGH_RISK_DIFF_RE["timer_added"].search(prod_diff):
        t1_reasons.append("timer_added")
    if HIGH_RISK_DIFF_RE["async_or_state_added"].search(prod_diff):
        t1_reasons.append("async_or_state_logic_added")
    if has_export_sig_change:
        t1_reasons.append("export_signature_changed")
    if len(code_files) > 3:
        t1_reasons.append(f"code_files ({len(code_files)} > 3)")
    if loc_changed > 60:
        t1_reasons.append(f"loc_changed ({loc_changed} > 60)")

    if override_tier in ("T0", "T1", "T2"):
        tier = override_tier
        reasons = [f"manual_override={override_tier}"] + t2_reasons + t1_reasons
    elif t2_reasons:
        tier = "T2"
        reasons = t2_reasons
    elif t1_reasons:
        tier = "T1"
        reasons = t1_reasons
    else:
        tier = "T0"
        reasons = [f"micro_change (code_files={len(code_files)}, loc={loc_changed})"]

    actions_map = {
        "T0": [
            "L1 static fast check (run_pr_gate.py --repo <repo>, <2s; omit --run-repo-checks to keep fast lane)",
            "Related unit tests if applicable (<10s fast lane; skip full test baseline, full build, L2 red-team & browser matrix)",
        ],
        "T1": [
            "Load matched stack packs + Top-3 postmortems",
            "L1 static check + repo checks/lint/typecheck (run_pr_gate.py --run-repo-checks) + full assertion-level test diff (diff_full_tests.py --generate-base)",
        ],
        "T2": [
            "Load matched stack packs + Top-3 postmortems",
            "Full L1 + repo checks/lint/typecheck (run_pr_gate.py --repo <repo> --run-repo-checks --strict-degraded) + full assertion-level test diff (diff_full_tests.py --generate-base) + production build (max 2 auto-heal rounds)",
            "L2 red-team checklist + explicit 3-state browser verification (VERIFIED_BROWSER / DEGRADED_STATIC_AND_UNIT / BLOCKED)",
        ],
    }

    return {
        "tier": tier,
        "reasons": reasons,
        "code_file_count": len(code_files),
        "total_changed_files": len(changed_files),
        "loc_changed": loc_changed,
        "recommended_actions": actions_map[tier],
    }


def select_recommended_packs(
    stack_info: Dict[str, object],
    tier_info: Dict[str, object],
    changed_files: Sequence[str],
    phase: str = "post",
    planned_files: Sequence[str] = (),
) -> List[str]:
    tags = set(stack_info.get("stack_tags", []))
    tier = str(tier_info.get("tier", "T0"))
    files_for_packs = list(changed_files) + list(planned_files)
    packs: List[str] = ["references/core-universal.md"]

    if "react" in tags:
        packs.append("references/stacks/react.md")
    if "vue" in tags:
        packs.append("references/stacks/vue.md")
    if "svelte" in tags:
        packs.append("references/stacks/svelte.md")
    if "nextjs" in tags:
        packs.append("references/stacks/nextjs.md")
    if "node-backend" in tags:
        packs.append("references/stacks/node-backend.md")

    has_bundler_tag = bool(tags & {"vite", "webpack", "rspack", "rollup", "esbuild"})
    bundler_scan_files = list(planned_files) if (phase == "pre" and planned_files) else files_for_packs
    touches_bundler_or_assets = any(
        BUNDLER_OR_ASSET_FILE_RE.search(f)
        or (tier != "T0" and STYLE_FILE_RE.search(f))
        or (phase == "pre" and tier != "T0" and ROUTER_PATH_RE.search(f))
        for f in bundler_scan_files
    )
    default_pre_bundler = (tier == "PRE") and (not planned_files) and has_bundler_tag
    if touches_bundler_or_assets or default_pre_bundler or (tier == "T2" and has_bundler_tag):
        packs.append("references/stacks/bundler-cache.md")

    touches_tests_or_ts = any(
        re.search(r"(?:tsconfig|vitest|jest|\.test\.|\.spec\.)", f, re.IGNORECASE)
        for f in files_for_packs
    )
    if tier in ("PRE", "T1", "T2") or touches_tests_or_ts:
        packs.append("references/stacks/testing.md")

    diff_matched_doms = set(str(x) for x in (stack_info.get("diff_matched_domains") or []))
    for d in stack_info.get("matched_domains", []):
        pp = str(d.get("pack_path", ""))
        dom = str(d.get("domain", ""))
        src = str(d.get("source", "deps"))
        # On clean T0/T1, do NOT load repo-dep domain packs unless diff actually matched the domain
        if tier in ("T0", "T1") and src == "deps" and dom not in diff_matched_doms:
            continue
        if pp and pp not in packs:
            packs.append(pp)

    return packs


def inspect_repo(
    repo: Path,
    base: Optional[str] = "auto",
    head: str = "HEAD",
    worktree: Optional[bool] = None,
    override_tier: str = "auto",
    phase: str = "auto",
    planned_files: Optional[Sequence[str]] = None,
    intent: str = "",
    *,
    audit_mode: bool = False,
) -> Dict[str, object]:
    if audit_mode and worktree is True:
        return {
            "status": "INVALID_ARGS",
            "error": "--audit-mode cannot be combined with --worktree.",
            "repo": str(repo),
        }
    eff_wt = False if audit_mode else worktree
    strict_refs = bool(audit_mode or ((base or "auto").strip().lower() != "auto" and eff_wt is False))
    diff_ctx = collect_diff_context(repo, base=base, head=head, worktree=eff_wt, strict_refs=strict_refs)
    if diff_ctx.get("ref_error"):
        return {
            "status": "AUDIT_SHA_UNRESOLVED",
            "error": str(diff_ctx["ref_error"]),
            "repo": str(repo),
            "base": base,
            "head": head,
            "audit_mode": audit_mode,
        }

    changed_files = list(diff_ctx.get("changed_files", []))
    internal_config_files = list(diff_ctx.get("internal_config_files", []))
    diff_text = str(diff_ctx.get("diff_text", ""))
    pfiles = _normalize_planned_files(planned_files)
    intent_clean = (intent or "").strip()

    if phase == "pre":
        resolved_phase = "pre"
    elif phase == "post":
        resolved_phase = "post"
    else:
        if pfiles or intent_clean:
            resolved_phase = "pre"
        elif len(changed_files) == 0 and not bool(diff_ctx.get("is_dirty")) and not internal_config_files:
            resolved_phase = "pre"
        else:
            resolved_phase = "post"

    use_wt = bool(diff_ctx.get("use_worktree"))
    cur_ref = "WORKTREE" if use_wt else str(diff_ctx.get("head_sha") or diff_ctx.get("head") or "HEAD")
    reader = RepoReader(repo, ref=(None if use_wt else cur_ref), audit_mode=audit_mode)
    generated_globs = read_config_generated_globs(repo, reader=reader, ref=(None if use_wt else cur_ref))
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

    scope_files = pfiles if resolved_phase == "pre" else changed_files
    stack_info = detect_repo_stack(
        repo,
        scope_files=scope_files or None,
        reader=reader,
        ref=(None if use_wt else cur_ref),
        diff_text=diff_text,
        clean_added_code=clean_added,
        clean_modified_code=clean_modified,
    )

    if resolved_phase == "pre":
        tier_info = classify_pre_tier(
            pfiles, intent_clean, override_tier=override_tier, repo=repo, packages=stack_info.get("packages")  # type: ignore[arg-type]
        )
    else:
        compare_ref = str(diff_ctx.get("compare_ref") or diff_ctx.get("base") or "") or None
        tier_info = classify_tier(
            changed_files,
            diff_text,
            override_tier=override_tier,
            repo=repo,
            base_ref=compare_ref,
            cur_ref=cur_ref,
            packages=stack_info.get("packages"),  # type: ignore[arg-type]
            reader=reader,
            audit_mode=audit_mode,
            generated_globs=generated_globs,
            rename_only_stats=diff_ctx.get("rename_only_stats"),  # type: ignore[arg-type]
        )

    packs = select_recommended_packs(
        stack_info,
        tier_info,
        changed_files,
        phase=resolved_phase,
        planned_files=pfiles,
    )

    pre_postmortem_cmd: Optional[str] = None
    pre_postmortem_template: Optional[str] = None
    if tier_info["tier"] in ("PRE", "T1", "T2"):
        pre_postmortem_cmd, pre_postmortem_template = _build_pre_postmortem_cmd(
            repo,
            stack_info,
            pfiles if resolved_phase == "pre" else changed_files[:5],
            intent_clean,
            bool(diff_ctx.get("is_git_repo")),
            phase=resolved_phase,
        )

    return {
        "repo": str(repo),
        "phase": resolved_phase,
        "audit_mode": audit_mode,
        "is_git_repo": diff_ctx["is_git_repo"],
        "cold_start": diff_ctx["cold_start"],
        "base": diff_ctx["base"],
        "base_sha": diff_ctx.get("base_sha"),
        "head_sha": diff_ctx.get("head_sha"),
        "base_fallback": diff_ctx["base_fallback"],
        "head": diff_ctx["head"],
        "use_worktree": diff_ctx["use_worktree"],
        "is_dirty": diff_ctx["is_dirty"],
        "internal_config_files": internal_config_files,
        "package_manager": stack_info["package_manager"],
        "is_monorepo": stack_info["is_monorepo"],
        "scoped_packages": stack_info.get("scoped_packages", []),
        "stack_tags": stack_info["stack_tags"],
        "matched_domains": stack_info.get("matched_domains", []),
        "diff_matched_domains": stack_info.get("diff_matched_domains", []),
        "test_runner": stack_info["test_runner"],
        "recommended_test_cmd": stack_info["recommended_test_cmd"],
        "tier": tier_info["tier"],
        "tier_reasons": tier_info["reasons"],
        "planned_files": pfiles,
        "intent": intent_clean,
        "changed_files_total": len(changed_files),
        "changed_code_files": sum(
            1 for f in changed_files
            if Path(f).suffix.lower() in CODE_EXTS
            and not is_test_file(f)
            and not is_internal_gate_path(f)
            and not is_generated_file(f, generated_globs)
        ),
        "loc_changed": tier_info["loc_changed"],
        "recommended_packs": packs,
        "pre_postmortem_cmd": pre_postmortem_cmd,
        "pre_postmortem_template": pre_postmortem_template,
        "recommended_actions": tier_info["recommended_actions"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Detect frontend repo stack, git baseline, worktree state & PR risk tier.")
    ap.add_argument("--repo", default=".", help="Target repository path")
    ap.add_argument("--base", default="auto", help="Base git ref (default: auto-detect origin/main -> origin/master -> main -> master)")
    ap.add_argument("--head", default="HEAD", help="Head git ref (or WORKTREE)")
    wt_group = ap.add_mutually_exclusive_group()
    wt_group.add_argument("--worktree", action="store_true", help="Include staged/unstaged/untracked working tree changes")
    wt_group.add_argument("--no-worktree", action="store_true", help="Inspect committed base...head diff only")
    ap.add_argument("--audit-mode", action="store_true", help="Mode B strict read-only PR audit (requires resolvable refs, forbids --worktree)")
    ap.add_argument("--phase", choices=["auto", "pre", "post"], default="auto", help="Lifecycle phase: pre (before coding), post (diff-based), or auto")
    ap.add_argument("--planned-files", nargs="*", default=[], help="Planned file path(s) for pre-write risk estimation")
    ap.add_argument("--intent", default="", help="Brief description of planned change for pre-write risk estimation")
    ap.add_argument("--tier", choices=["auto", "T0", "T1", "T2"], default="auto", help="Override automatic risk tier")
    ap.add_argument("--json", action="store_true", help="Output JSON")
    args = ap.parse_args()

    if args.audit_mode and args.worktree:
        print("ERROR: --audit-mode cannot be combined with --worktree.", file=sys.stderr)
        sys.exit(2)

    wt_flag: Optional[bool] = True if args.worktree else (False if (args.no_worktree or args.audit_mode) else None)
    res = inspect_repo(
        Path(args.repo).resolve(),
        base=args.base,
        head=args.head,
        worktree=wt_flag,
        override_tier=args.tier,
        phase=args.phase,
        planned_files=args.planned_files,
        intent=args.intent,
        audit_mode=args.audit_mode,
    )

    if res.get("status") in ("AUDIT_SHA_UNRESOLVED", "INVALID_ARGS"):
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"ERROR: {res.get('status')}: {res.get('error')}", file=sys.stderr)
        sys.exit(2)

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return

    mode = "PRE-WRITE" if res["phase"] == "pre" else ("WORKTREE" if res["use_worktree"] else f"{res['base']}...{res['head']}")
    tags_str = ", ".join(res["stack_tags"]) if res["stack_tags"] else "generic"
    print(
        f"STACK DETECT: phase={res['phase']} | tier={res['tier']} | pm={res['package_manager']} | runner={res['test_runner']} "
        f"| stack=[{tags_str}] | diff={mode} | files={res['changed_files_total']} (code={res['changed_code_files']}, loc={res['loc_changed']})"
    )
    print("  Reasons: " + "; ".join(res["tier_reasons"]))
    print("  Load Packs:")
    for p in res["recommended_packs"]:
        print(f"    - {p}")
    if res.get("pre_postmortem_cmd"):
        cmd_label = "Post-Write Postmortem Cmd:" if res["phase"] == "post" else "Pre-Write Postmortem Cmd:"
        print(f"  {cmd_label}")
        print(f"    {res['pre_postmortem_cmd']}")
    elif res.get("pre_postmortem_template"):
        print("  Pre-Write Query Template (replace <topic>):")
        print(f"    {res['pre_postmortem_template']}")
    print("  Next Actions:")
    for a in res["recommended_actions"]:
        print(f"    - {a}")


if __name__ == "__main__":
    main()
