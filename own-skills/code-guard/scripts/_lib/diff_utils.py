"""Shared diff parsing, path classification, generated-file filtering & UI micro-edit guards (Python 3.9+ stdlib only).

DAG invariant: depends strictly on `_lib.git_env` and `_lib.js_lexer` (NEVER imports `detect_stack` or `run_pr_gate`).
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

from _lib.git_env import (
    CODE_EXTS,
    STYLE_EXTS,
    RepoReader,
    _strip_dot_slash,
    is_internal_gate_path,
    is_lockfile_path,
    is_test_file,
)
from _lib.js_lexer import (
    extract_sfc_scripts,
    strip_comments_and_strings,
    strip_comments_only,
)

APP_ENTRY_PATH_RE = re.compile(
    r"^(?:(?:apps|packages|libs|web)/[^/]+/)?"
    r"(?:(?:src|public)/)?(?:index\.html|(?:index|main|entry|App|app|application)\.(?:[cm]?[jt]sx?|vue|svelte))$|"
    r"^(?:(?:apps|packages|libs|web)/[^/]+/)?(?:src/)?(?:app/(?:layout|error|global-error)\.[jt]sx?|pages/_(?:app|document)\.[jt]sx?)$"
)

ROUTER_PATH_RE = re.compile(
    r"(?:^|/)(?:router|routes)(?:/|\.[cm]?[jt]sx?$)",
    re.IGNORECASE,
)

BUILD_CONFIG_PATH_RE = re.compile(
    r"(?:^|/)(?:package\.json|_headers|vercel\.json|netlify\.toml|tsconfig[^/]*\.json|angular\.json|"
    r"(?:vite|webpack|rspack|rsbuild|esbuild|next|nuxt|craco|config-overrides|vitest|jest)\.config\.[^/]+)$",
    re.IGNORECASE,
)

AUTH_PAYMENT_PATH_RE = re.compile(
    r"^(?!.*(?:^|/)(?:locales?|translations?|messages|docs?)/)"
    r"(?!.*\.(?:json|ya?ml|md|mdx|txt|css|less|scss|sass|styl|svg|png|jpe?g|gif|webp|avif|ico)$)"
    r".*(?:auth(?!or(?!iz))|payment|checkout|billing|wallet|login|oauth)",
    re.IGNORECASE,
)

AUTH_POLICY_PATH_RE = re.compile(
    r"(?:^|/)(?:admin|rbac|acl|policy|policies|permissions?|guards?|middlewares?)(?:/|\.[cm]?[jt]sx?$)",
    re.IGNORECASE,
)

DB_MIGRATION_PATH_RE = re.compile(
    r"(?:(?:^|/)(?:migrations?|prisma|drizzle|alembic)/|\.(?:sql|prisma)$)",
    re.IGNORECASE,
)

# Excludes frontend client wrappers under src/api/ (both root and Monorepo e.g. apps/web/src/api/*)
FRONTEND_API_CLIENT_EXCL_RE = re.compile(r"(?:^|/)src/api/", re.IGNORECASE)

# Captures backend handlers + Next.js App/Pages Router API handlers
SERVER_HANDLER_PATH_RE = re.compile(
    r"(?:^|/)(?:routes|controllers|handlers|workers|server|app/api|pages/api)/|^api/",
    re.IGNORECASE,
)

I18N_INIT_PATH_RE = re.compile(
    r"(?:^|/)i18n(?:/(?:index|config|init|setup|loader|provider)[^/]*\.[cm]?[jt]sx?|\.[cm]?[jt]sx?)$",
    re.IGNORECASE,
)

SENSITIVE_PATH_RE = re.compile(
    "(?:"
    + APP_ENTRY_PATH_RE.pattern
    + ")|(?:"
    + ROUTER_PATH_RE.pattern
    + ")|(?:"
    + BUILD_CONFIG_PATH_RE.pattern
    + ")|(?:"
    + AUTH_PAYMENT_PATH_RE.pattern
    + ")|(?:"
    + I18N_INIT_PATH_RE.pattern
    + ")",
    re.IGNORECASE,
)

GENERATED_FILE_RE = re.compile(
    r"(?:"
    r"\.(?:generated|gen)\.[^/]+$"
    r"|(?:^|/)(?:generated|__generated__|openapi)/"
    r"|\.d\.ts$"
    r"|\.pb\.[^/]+$"
    r")",
    re.IGNORECASE,
)

BUNDLER_OR_ASSET_FILE_RE = re.compile(
    r"(?:(?:^|/)(?:(?:vite|next|nuxt|rspack|rsbuild|rollup|esbuild|craco)\.config\.[^/]+|"
    r"(?:webpack|config-overrides)\.[^/]+|"
    r"tsconfig[^/]*\.json|package\.json|_headers|vercel\.json|netlify\.toml|[^/]*\.html)$|"
    r"\.(?:webp|avif|png|gif|jpe?g|svg|ico|woff2?|ttf|eot)$)",
    re.IGNORECASE,
)
STYLE_FILE_RE = re.compile(r"\.(?:css|less|scss|sass|styl|pcss|postcss)$", re.IGNORECASE)
NON_LOGIC_EXTS = STYLE_EXTS | {".styl", ".pcss", ".postcss", ".svg", ".md", ".mdx", ".txt", ".json", ".yaml", ".yml", ".toml"}

UI_COMPONENT_EXTS = {".tsx", ".jsx", ".vue", ".svelte"}
NON_UI_LOGIC_DIR_RE = re.compile(
    r"(?:^|/)(?:api|apis|services?|stores?|hooks?|middlewares?|guards?|utils?|libs?|server|actions|providers?|contexts?|sdk|requests?|models?|controllers?)/",
    re.IGNORECASE,
)
NON_UI_STEM_RE = re.compile(
    r"^(?:use[A-Z]|with[A-Z]|.*(?:Provider|Context|Guard|Middleware|Router|Service|Client|Store|Hook|Api|Manager|Handler))$",
)
UI_SAFE_ATTR_STR_RE = re.compile(
    r"""\b(className|class|style|title|placeholder|aria-label|aria-describedby|alt|label|helperText|data-testid)\s*=\s*(?:"[^"\n]*"|'[^'\n]*')"""
)
JSX_TEXT_BETWEEN_TAGS_RE = re.compile(r">([^<>{}\n]+)<")

# Two-stage UI micro-copy/style guard:
# Pass 1 runs AFTER masking safe copy attrs (`placeholder="Enter https://..."` OK) and BEFORE stripping all strings
# so `href="https://evil.example"` or `action="/api/pay"` is always caught.
UI_URL_OR_AUTH_STR_RE = re.compile(
    r"(?:https?://|/(?:api|auth|login|oauth|pay|payment|checkout|billing)\b|Bearer\s+)",
    re.IGNORECASE,
)
# Pass 2 runs AFTER `_mask_ui_copy_and_style()` + `strip_comments_and_strings()` so apostrophes like `Don't`
# or safe copy text never trigger false positives, while logic/locks/precision always fail exemption.
UI_LOGIC_FORBIDDEN_PASS2_RE = re.compile(
    r"(?:\b(?:import|export|fetch|axios|XMLHttpRequest|WebSocket|localStorage|sessionStorage|cookie|"
    r"document\.|window\.|location\.|navigate|router|redirect|"
    r"useEffect|useLayoutEffect|useState|useReducer|useContext|useCallback|useMemo|"
    r"watch|watchEffect|computed|reactive|async|await|Promise|setTimeout|setInterval|"
    r"try|catch|throw|if|switch|for|while|"
    r"inFlight|submitting|mutex|Symbol|nonce|decimals|BigInt|toFixed|parseFloat|AbortController)\b"
    r"|\bNumber\s*\("
    r"|\bMath\s*\.\s*(?:pow|round|floor|ceil|trunc)\s*\("
    r"|10\s*\*\*"
    r"|(?<![.\w$])\$(?:effect|state|derived)\b"
    r"|return\s+null\b)",
    re.IGNORECASE,
)
UI_DISABLED_PROP_RE = re.compile(r"\b(?:disabled|loading|pending|isLocked)\s*=(?!=)")

# Combined alias preserved for legacy callers
UI_LOGIC_FORBIDDEN_RE = re.compile(
    "(?:" + UI_LOGIC_FORBIDDEN_PASS2_RE.pattern + ")|(?:" + UI_URL_OR_AUTH_STR_RE.pattern + ")",
    re.IGNORECASE,
)

PURE_CSS_PROP_LINE_RE = re.compile(r"^[a-zA-Z-]+\s*:\s*[^;{}]+;?\s*$")
PURE_PLAIN_TEXT_LINE_RE = re.compile(r"^[^<>{}()=;]+$")
STATIC_JSX_TAG_NO_EXPR_RE = re.compile(r"^<[^<>{}]+>$")

_BARREL_FILE_RE = re.compile(r"(?:^|/)index\.[cm]?[jt]sx?$", re.IGNORECASE)
_PURE_BARREL_REEXPORT_RE = re.compile(
    r"^\s*export\s+(?:type\s+)?(?:\*(?:\s+as\s+[A-Za-z_$][\w$]*)?|\{[^;{}]*\})\s*from\s+['\"][^'\"]+['\"]\s*;?\s*$"
)
_ASSERTION_CALL_RE = re.compile(r"(?<![.\w$])(?:expect\s*\(|assert(?:\.[A-Za-z_$][\w$]*)?\s*\()")


def is_generated_file(rel_path: str, extra_globs: Sequence[str] = ()) -> bool:
    """Return True if `rel_path` matches built-in GENERATED_FILE_RE or configured `generated_globs`."""
    norm = _strip_dot_slash(rel_path)
    if not norm:
        return False
    if GENERATED_FILE_RE.search(norm):
        return True
    for g in extra_globs or ():
        pat = _strip_dot_slash(str(g).strip())
        if not pat:
            continue
        if _glob_matches(norm, pat):
            return True
    return False


def _glob_matches(path: str, pattern: str) -> bool:
    if "**" not in pattern:
        return fnmatch.fnmatchcase(path, pattern)
    parts: List[str] = ["^"]
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    parts.append("(?:.*/)?")
                    i += 3
                    continue
                parts.append(".*")
                i += 2
                continue
            parts.append("[^/]*")
        elif ch == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(ch))
        i += 1
    parts.append("$")
    return bool(re.match("".join(parts), path))


def is_server_handler_path(rel_path: str) -> bool:
    """Return True for backend handlers and Next.js app/api & pages/api handlers; excludes frontend src/api/."""
    norm = _strip_dot_slash(rel_path)
    if FRONTEND_API_CLIENT_EXCL_RE.search(norm):
        return False
    return bool(SERVER_HANDLER_PATH_RE.search(norm))


def is_frontend_api_client_path(rel_path: str) -> bool:
    """Return True for frontend internal API wrappers matching `(?:^|/)src/api/`."""
    return bool(FRONTEND_API_CLIENT_EXCL_RE.search(_strip_dot_slash(rel_path)))


def is_pure_barrel_reexport_line(rel_path: str, line: str) -> bool:
    """Return True if `rel_path` is a barrel index file and `line` is a pure re-export path line."""
    if not _BARREL_FILE_RE.search(_strip_dot_slash(rel_path)):
        return False
    return bool(_PURE_BARREL_REEXPORT_RE.match(strip_comments_only(line).strip()))


def _is_auth_payment_ui_component_only(rel_path: str) -> bool:
    """Return True if `rel_path` hits ONLY AUTH_PAYMENT_PATH_RE and is a pure UI component file."""
    norm = _strip_dot_slash(rel_path)
    if not AUTH_PAYMENT_PATH_RE.search(norm):
        return False
    if (
        APP_ENTRY_PATH_RE.search(norm)
        or ROUTER_PATH_RE.search(norm)
        or BUILD_CONFIG_PATH_RE.search(norm)
        or I18N_INIT_PATH_RE.search(norm)
    ):
        return False
    p = Path(norm)
    if p.suffix.lower() not in UI_COMPONENT_EXTS:
        return False
    if NON_UI_LOGIC_DIR_RE.search(norm):
        return False
    if NON_UI_STEM_RE.match(p.stem):
        return False
    return True


def _mask_ui_copy_and_style(line: str) -> str:
    s = UI_SAFE_ATTR_STR_RE.sub(r"\1=__UI_STR__", line)
    s = JSX_TEXT_BETWEEN_TAGS_RE.sub(">__UI_TXT__<", s)
    return re.sub(r"\s+", " ", s).strip()


def _line_passes_two_stage_ui_guard(line: str) -> bool:
    """Run Pass 1 (URL/auth literals after safe-attr mask) + Pass 2 (logic/locks/precision after strip)."""
    pass1_masked = UI_SAFE_ATTR_STR_RE.sub(r"\1=__UI_STR__", line)
    if UI_URL_OR_AUTH_STR_RE.search(pass1_masked):
        return False
    pass2_masked = _mask_ui_copy_and_style(line)
    pass2_stripped = strip_comments_and_strings(pass2_masked)
    if UI_LOGIC_FORBIDDEN_PASS2_RE.search(pass2_stripped):
        return False
    return True


def _is_pure_ui_text_or_css_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    if not _line_passes_two_stage_ui_guard(s):
        return False
    if UI_DISABLED_PROP_RE.search(_mask_ui_copy_and_style(s)):
        return False
    if PURE_CSS_PROP_LINE_RE.match(s) and not re.match(r"^on[A-Z]", s):
        return True
    if PURE_PLAIN_TEXT_LINE_RE.match(s):
        return True
    if STATIC_JSX_TAG_NO_EXPR_RE.match(s) and not re.search(r"\b(?:on[A-Z]\w*|href|action|formAction)\s*=", s):
        return True
    # Pure comment line
    if s.startswith(("//", "/*", "*", "<!--")):
        return True
    return False


def _is_micro_copy_or_style_only_chunk(chunk_text: str, max_lines: int = 15) -> bool:
    """Return True iff a UI component's git diff chunk is <= max_lines LOC and modifies ONLY copy/style/className."""
    changed_lines = [
        l[1:]
        for l in chunk_text.splitlines()
        if (l.startswith("+") and not l.startswith("+++")) or (l.startswith("-") and not l.startswith("---"))
    ]
    if not changed_lines or len(changed_lines) > max_lines:
        return False
    if not all(_line_passes_two_stage_ui_guard(l) for l in changed_lines):
        return False

    hunk_parts = re.split(r"(?=^@@ )", chunk_text, flags=re.MULTILINE)
    saw_hunk = False
    for hp in hunk_parts:
        if not hp.startswith("@@ "):
            continue
        saw_hunk = True
        blocks: List[Tuple[List[str], List[str]]] = []
        cur_rem: List[str] = []
        cur_add: List[str] = []
        for raw in hp.splitlines()[1:]:
            if raw.startswith("-") and not raw.startswith("---"):
                if cur_add:
                    blocks.append((cur_rem, cur_add))
                    cur_rem, cur_add = [], []
                if raw[1:].strip():
                    cur_rem.append(raw[1:])
            elif raw.startswith("+") and not raw.startswith("+++"):
                if raw[1:].strip():
                    cur_add.append(raw[1:])
            else:
                if cur_rem or cur_add:
                    blocks.append((cur_rem, cur_add))
                    cur_rem, cur_add = [], []
        if cur_rem or cur_add:
            blocks.append((cur_rem, cur_add))

        for rem_b, add_b in blocks:
            if len(rem_b) == len(add_b) and rem_b:
                for r, a in zip(rem_b, add_b):
                    mr = _mask_ui_copy_and_style(r)
                    ma = _mask_ui_copy_and_style(a)
                    if mr == ma:
                        # Skeleton identical (even if it carries unchanged disabled={busy} prop!)
                        continue
                    if UI_DISABLED_PROP_RE.search(mr) or UI_DISABLED_PROP_RE.search(ma):
                        return False
                    if not (_is_pure_ui_text_or_css_line(r) and _is_pure_ui_text_or_css_line(a)):
                        return False
            else:
                for x in rem_b + add_b:
                    mx = _mask_ui_copy_and_style(x)
                    if UI_DISABLED_PROP_RE.search(mx):
                        return False
                    if not _is_pure_ui_text_or_css_line(x):
                        return False
    return saw_hunk


def split_diff_chunks_by_file(diff_text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not diff_text:
        return out
    for chunk in re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE):
        if not chunk.startswith("diff --git "):
            continue
        first_line = chunk.splitlines()[0]
        m = re.search(r" b/(.+)$", first_line)
        if m:
            out[_strip_dot_slash(m.group(1).strip())] = chunk
    return out


def parse_diff_by_file(diff_text: str) -> Dict[str, Dict[str, object]]:
    """Parse unified git diff into per-file `{added: [(ln, text)], removed: [text], hunk_ranges: [(lo, hi)]}`."""
    files: Dict[str, Dict[str, object]] = {}
    cur: Optional[str] = None
    lineno = 0
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            m = re.search(r" b/(.+)$", raw)
            cur = _strip_dot_slash(m.group(1).strip()) if m else None
            if cur:
                files[cur] = {"added": [], "removed": [], "hunk_ranges": []}
        elif raw.startswith("@@ ") and cur:
            m = re.search(r"\+(\d+)(?:,(\d+))?", raw)
            if m:
                start_ln = int(m.group(1))
                cnt = int(m.group(2)) if m.group(2) is not None else 1
                lineno = start_ln
                end_ln = max(start_ln, start_ln + max(cnt, 1) - 1)
                files[cur]["hunk_ranges"].append((start_ln, end_ln))  # type: ignore[union-attr]
            else:
                lineno = 0
        elif cur and raw.startswith("+") and not raw.startswith("+++"):
            files[cur]["added"].append((lineno, raw[1:]))  # type: ignore[union-attr]
            lineno += 1
        elif cur and raw.startswith("-") and not raw.startswith("---"):
            files[cur]["removed"].append(raw[1:])  # type: ignore[union-attr]
        elif cur and not raw.startswith("\\"):
            lineno += 1
    return files


def detect_ui_micro_edit_files(
    diff_text: str,
    *,
    generated_globs: Sequence[str] = (),
    max_lines: int = 30,
) -> Set[str]:
    """Identify UI component files (`.tsx/.jsx/.vue/.svelte`) whose diff is a <= max_lines pure copy/style edit."""
    out: Set[str] = set()
    for rel, chunk in split_diff_chunks_by_file(diff_text).items():
        if is_test_file(rel) or is_internal_gate_path(rel) or is_generated_file(rel, generated_globs):
            continue
        p = Path(rel)
        if p.suffix.lower() not in UI_COMPONENT_EXTS:
            continue
        if NON_UI_LOGIC_DIR_RE.search(rel) or NON_UI_STEM_RE.match(p.stem):
            continue
        if _is_micro_copy_or_style_only_chunk(chunk, max_lines=max_lines):
            out.add(rel)
    return out


def collect_clean_added_code(
    by_file: Dict[str, Dict[str, object]],
    reader: RepoReader,
    cur_ref: Optional[str],
    *,
    generated_globs: Sequence[str] = (),
) -> str:
    """Build comment-stripped added production code across non-test, non-generated code files."""
    parts: List[str] = []
    for fname, hunks in by_file.items():
        if (
            is_test_file(fname)
            or is_internal_gate_path(fname)
            or is_generated_file(fname, generated_globs)
            or Path(fname).suffix.lower() not in CODE_EXTS
        ):
            continue
        added_tuples: List[Tuple[int, str]] = list(hunks.get("added") or [])  # type: ignore[arg-type]
        if not added_tuples:
            continue
        raw_cur = reader.read(cur_ref, fname) if cur_ref is not None else reader.read(None, fname)
        if raw_cur is not None:
            is_sfc = Path(fname).suffix.lower() in (".vue", ".svelte")
            script_cur = extract_sfc_scripts(raw_cur) if is_sfc else raw_cur
            stripped_lines = strip_comments_only(script_cur).splitlines()
            added_lines = [
                stripped_lines[ln - 1]
                for ln, _ in added_tuples
                if 1 <= ln <= len(stripped_lines)
            ]
            if added_lines:
                parts.append("\n".join(added_lines))
        else:
            raw_added = "\n".join(l for _, l in added_tuples)
            if raw_added:
                parts.append(strip_comments_only(raw_added))
    return "\n".join(parts)


def collect_clean_modified_code(
    by_file_or_files: Union[Dict[str, Dict[str, object]], Sequence[str]],
    reader: RepoReader,
    cur_ref: Optional[str],
    *,
    generated_globs: Sequence[str] = (),
    ui_micro_edit_files: Iterable[str] = (),
) -> str:
    """Collect comment-stripped code for Channel-2 domain sniffing.

    - Logic/service files: full comment-stripped current file body (guarantees recall on patches to legacy files).
    - `ui_micro_edit_files` (<=30L pure style/copy edits): ONLY changed added hunks (prevents untouched
      legacy domain strings in the same `.tsx` file from causing false domain activation).
    - Skips tests, internal gate paths, and generated files.
    """
    ui_micro_set = {_strip_dot_slash(x) for x in ui_micro_edit_files}
    by_file_map: Dict[str, Dict[str, object]] = (
        by_file_or_files if isinstance(by_file_or_files, dict) else {f: {"added": []} for f in by_file_or_files}
    )
    parts: List[str] = []
    for raw_f, hunks in by_file_map.items():
        fname = _strip_dot_slash(raw_f)
        if (
            is_test_file(fname)
            or is_internal_gate_path(fname)
            or is_lockfile_path(fname)
            or is_generated_file(fname, generated_globs)
            or Path(fname).suffix.lower() not in CODE_EXTS
        ):
            continue
        raw_cur = reader.read(cur_ref, fname) if cur_ref is not None else reader.read(None, fname)
        if fname in ui_micro_set:
            added_tuples: List[Tuple[int, str]] = list(hunks.get("added") or [])  # type: ignore[arg-type]
            if raw_cur is not None and added_tuples:
                is_sfc = Path(fname).suffix.lower() in (".vue", ".svelte")
                script_cur = extract_sfc_scripts(raw_cur) if is_sfc else raw_cur
                stripped_lines = strip_comments_only(script_cur).splitlines()
                hunk_lines = [
                    stripped_lines[ln - 1]
                    for ln, _ in added_tuples
                    if 1 <= ln <= len(stripped_lines)
                ]
                if hunk_lines:
                    parts.append("\n".join(hunk_lines))
            elif added_tuples:
                parts.append(strip_comments_only("\n".join(l for _, l in added_tuples)))
            continue

        if raw_cur is not None:
            is_sfc = Path(fname).suffix.lower() in (".vue", ".svelte")
            script_cur = extract_sfc_scripts(raw_cur) if is_sfc else raw_cur
            cleaned = strip_comments_only(script_cur)
            if cleaned.strip():
                parts.append(cleaned)
        else:
            added_tuples = list(hunks.get("added") or [])  # type: ignore[arg-type]
            if added_tuples:
                parts.append(strip_comments_only("\n".join(l for _, l in added_tuples)))
    return "\n".join(parts)


def compute_non_ui_logic_loc(
    by_file: Dict[str, Dict[str, object]],
    *,
    generated_globs: Sequence[str] = (),
) -> int:
    """Count diff net added+removed non-UI business logic lines (NEVER total file lines).

    Excludes test files, generated files, CSS/SVG/MD/JSON files, blank/comment lines,
    and pure JSX/template copy/style lines.
    """
    total = 0
    for raw_f, hunks in by_file.items():
        fname = _strip_dot_slash(raw_f)
        if (
            is_test_file(fname)
            or is_internal_gate_path(fname)
            or is_lockfile_path(fname)
            or is_generated_file(fname, generated_globs)
        ):
            continue
        ext = Path(fname).suffix.lower()
        if ext in NON_LOGIC_EXTS or ext not in CODE_EXTS:
            continue
        is_ui_ext = ext in UI_COMPONENT_EXTS
        added_tuples: List[Tuple[int, str]] = list(hunks.get("added") or [])  # type: ignore[arg-type]
        removed_lines: List[str] = list(hunks.get("removed") or [])  # type: ignore[arg-type]
        for _, line in added_tuples:
            s = line.strip()
            if not s or s.startswith(("//", "/*", "*", "<!--")):
                continue
            if is_ui_ext and _is_pure_ui_text_or_css_line(s):
                continue
            total += 1
        for line in removed_lines:
            s = line.strip()
            if not s or s.startswith(("//", "/*", "*", "<!--")):
                continue
            if is_ui_ext and _is_pure_ui_text_or_css_line(s):
                continue
            total += 1
    return total


def compute_test_assertion_net_delta(by_file: Dict[str, Dict[str, object]]) -> int:
    """Compute net delta (`added - removed`) of `expect(` / `assert(` calls across modified test files."""
    added_cnt = 0
    removed_cnt = 0
    for raw_f, hunks in by_file.items():
        fname = _strip_dot_slash(raw_f)
        if not is_test_file(fname) or Path(fname).suffix.lower() not in CODE_EXTS:
            continue
        added_text = strip_comments_only("\n".join(l for _, l in (hunks.get("added") or [])))  # type: ignore[misc]
        removed_text = strip_comments_only("\n".join(hunks.get("removed") or []))  # type: ignore[arg-type]
        added_cnt += len(_ASSERTION_CALL_RE.findall(added_text))
        removed_cnt += len(_ASSERTION_CALL_RE.findall(removed_text))
    return added_cnt - removed_cnt
