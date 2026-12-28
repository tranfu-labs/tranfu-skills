"""Pure L1 advisory gate checkers (G12-G15) & L2 control-plane sharding/contract planner (Python 3.9+ stdlib only).

DAG invariant: depends strictly on `_lib.config`, `_lib.git_env`, `_lib.js_lexer`, `_lib.diff_utils`.
Domain-cleanliness invariant: 0 hardcoded business/blockchain/vendor identifiers.
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

from _lib.diff_utils import (
    APP_ENTRY_PATH_RE,
    AUTH_PAYMENT_PATH_RE,
    AUTH_POLICY_PATH_RE,
    BUILD_CONFIG_PATH_RE,
    DB_MIGRATION_PATH_RE,
    I18N_INIT_PATH_RE,
    ROUTER_PATH_RE,
    is_frontend_api_client_path,
    is_generated_file,
    is_pure_barrel_reexport_line,
    is_server_handler_path,
)
from _lib.git_env import (
    CODE_EXTS,
    RepoReader,
    _resolve_file_package_dir,
    _strip_dot_slash,
    git_run,
    is_internal_gate_path,
    is_test_file,
)
from _lib.js_lexer import (
    _extract_balanced_call_args,
    _find_enclosing_function_header,
    _find_enclosing_function_span,
    _iter_test_blocks,
    strip_comments_and_strings,
    strip_comments_only,
)

# Unified inline exemption syntax: `// code-guard-allow: <token> -- <reason>` (compat `pr-gate-allow: deleted-side-effect`)
INLINE_EXEMPTION_RE = re.compile(
    r"(?://|/\*)\s*(?:code-guard|pr-gate)-allow\s*:\s*([a-z0-9_-]+)(?:\s*--\s*(.+?))?(?:\s*\*/)?\s*$",
    re.IGNORECASE,
)
ALLOWED_EXEMPTION_TOKENS: Dict[str, str] = {
    "deleted-side-effect": "G4_DELETED_IMPORT_SIDE_EFFECT",
    "single-file-bloat": "G12_SINGLE_FILE_BLOAT",
    "wire-method": "G13_FORBIDDEN_WIRE_METHOD",
    "external-fetch": "G14_EXTERNAL_FETCH_NO_REDIRECT",
    "test-early-return": "G15_TEST_SILENT_RETURN_GUARD",
}

# G14 call matchers
_FETCH_OR_HTTP_CALL_RE = re.compile(
    r"(?:"
    r"(?:(?<![.\w$])|\b(?:globalThis|window)\.)fetch"
    r"|(?<![.\w$])axios(?:\.(?:get|post|put|patch|delete|head|request))?"
    r"|(?<![.\w$])got(?:\.(?:get|post|put|patch|delete|head|stream))?"
    r")\s*\("
)
_FETCH_ALIAS_TYPE_RE = re.compile(
    r"\b([A-Za-z_$][\w$]*)\s*\??\s*:\s*typeof\s+(?:globalThis\.|window\.)?fetch\b"
)
_FETCH_ALIAS_ASSIGN_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?!.*\bawait\b)[^;\n]*\b(?:fetchImpl|fetchFn|(?:globalThis\.|window\.)?fetch)\b(?!\s*\()"
)
_RELATIVE_LITERAL_RE = re.compile(r"""^\s*(?:['"`])\/(?!\/)""")
_ABS_URL_LITERAL_RE = re.compile(r"""^\s*['"`]((?:https?:)?//[^'"`\s]+)['"`]""", re.IGNORECASE)
_FIRST_PARTY_API_HEURISTIC_RE = re.compile(r"^https://api\.", re.IGNORECASE)
_UNTRUSTED_MEDIA_HINT_RE = re.compile(
    r"(?:offchain|metadata|logo|image|avatar|cdn|ipfs|arweave|proxy|webhook|icon|thumb|media)",
    re.IGNORECASE,
)
_SRC_API_SAFE_IDENT_RE = re.compile(r"^(?:endpoint|path|route|apiPath)$")
_EXTERNAL_IDENT_HINT_RE = re.compile(
    r"(?:dest|href|feed|uri|remote|external|callback|webhook|target|rpc|logo|image|metadata|proxy)",
    re.IGNORECASE,
)
_SAME_ORIGIN_GUARD_RE = re.compile(
    r"startsWith\s*\(\s*['\"]\/['\"]\s*\)[\s\S]{0,80}!\s*[A-Za-z_$][\w$.]*\.startsWith\s*\(\s*['\"]\/\/['\"]\s*\)"
    r"|/\^\\/\(\?!\\/\)/"
)
_URL_SSRF_SANITIZER_RE = re.compile(
    r"\b(?:sanitize\w*Url|validate\w*Url|assertSafe\w*Url|isSafe\w*Url|isAllowed\w*Host|isAllowed\w*Url|"
    r"checkSsrf|guardSsrf|ssrfGuard|ALLOWED_HOSTS|ALLOWLIST_HOSTS|TRUSTED_HOSTS)\b"
    r"|new\s+URL\s*\([\s\S]{0,240}\b(?:protocol|hostname|origin)\b"
)
_REDIRECT_SAFE_FETCH_RE = re.compile(r"""\bredirect\s*:\s*['"](?:manual|error)['"]""")
_REDIRECT_FOLLOW_FETCH_RE = re.compile(r"""\bredirect\s*:\s*['"]follow['"]""")
_AXIOS_SAFE_REDIRECT_RE = re.compile(r"\bmaxRedirects\s*:\s*0\b")
_AXIOS_FOLLOW_REDIRECT_RE = re.compile(r"\bmaxRedirects\s*:\s*[1-9]\d*\b")
_GOT_SAFE_REDIRECT_RE = re.compile(r"\bfollowRedirect\s*:\s*false\b")
_GOT_FOLLOW_REDIRECT_RE = re.compile(r"\bfollowRedirect\s*:\s*true\b")
_CRED_OMIT_RE = re.compile(r"""\bcredentials\s*:\s*['"]omit['"]""")
_CRED_INCLUDE_RE = re.compile(r"""\bcredentials\s*:\s*['"]include['"]""")

# G15 matchers
_TAUTOLOGY_EXPECT_RE = re.compile(
    r"""\bexpect\s*\(\s*(?:true|false|1|0|null|undefined|['"`][^'"`]*['"`])\s*\)\s*\.\s*(?:toBe|toEqual|toStrictEqual|toBeTruthy|toBeFalsy|toBeNull|toBeUndefined)\s*\("""
)
_TAUTOLOGY_ASSERT_RE = re.compile(r"\bassert(?:\.ok)?\s*\(\s*true\s*\)")
_ANY_ASSERTION_RE = re.compile(r"\b(?:expect\s*\(|assert(?:\.[A-Za-z_$][\w$]*)?\s*\()")

# Risk-domain & contract matchers (strictly domain-neutral)
_AUTH_KW_RE = re.compile(
    r"\b(?:rbac|acl|isAdmin|requireAuth|checkPermission|hasPermission|verifyJwt|verifyToken|sessionToken|"
    r"authorize|ownership|ownerId|tenantId|authorizeRequest|middleware|bearer)\b",
    re.IGNORECASE,
)
_SERVER_WRITE_OR_AUTH_RE = re.compile(
    r"\b(?:POST|PUT|PATCH|DELETE|prisma\.|db\.|knex|drizzle|insert\s+into|update\s+\w+\s+set|delete\s+from|"
    r"createOrder|updateOrder|deleteOrder|mutate|transaction|requireAuth|getSession|verifyJwt|authorize)\b",
    re.IGNORECASE,
)
_CACHE_PATH_RE = re.compile(r"(?:cache|storage|persist|store|state|redis|indexeddb)", re.IGNORECASE)
_CACHE_CODE_RE = re.compile(
    r"\b(?:localStorage|sessionStorage|indexedDB|redis|ioredis|AbortController|AbortSignal|cacheKey|ttlMs|staleWhileRevalidate)\b"
)
_CACHE_KEY_CONST_RE = re.compile(r"\b(?:CACHE_KEY|STORAGE_KEY|CACHE_VERSION|REDIS_PREFIX)\b")
_DB_SQL_RE = re.compile(r"\b(?:prisma\.\$executeRaw|prisma\.\$queryRaw|CREATE\s+TABLE|ALTER\s+TABLE|DROP\s+TABLE|MIGRATION)\b", re.IGNORECASE)
_EXTRA_EXT_CLIENT_RE = re.compile(
    r"\b(?:undici|node-fetch|http\.request|https\.request|new\s+WebSocket|axios(?:\.(?:get|post|put|patch|delete|head|request))?|got(?:\.(?:get|post|put|patch|delete|head))?)\s*\("
)
_SHARED_CONTRACT_DIR_RE = re.compile(
    r"(?:^|/)(?:src/)?(?:core|shared|common|contracts|services)/|"
    r"(?:^|/)packages/[^/]+/src/index\.[cm]?[jt]sx?$|"
    r"(?:^|/)src/index\.[cm]?[jt]sx?$",
    re.IGNORECASE,
)
_UTILS_LEAF_RE = re.compile(r"(?:^|/)(?:src/)?utils/", re.IGNORECASE)
_EXPORT_DECL_RE = re.compile(
    r"^\s*export\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?(type|interface|enum|function|const|class)\s+([A-Za-z_$][\w$]*)"
)
_API_ROUTE_DEF_RE = re.compile(
    r"""\b(?:app|router|fastify|server)\.(get|post|put|patch|delete)\s*\(\s*['"]([^'"]+)['"]""",
    re.IGNORECASE,
)
_NEXT_ROUTE_EXPORT_RE = re.compile(r"\bexport\s+(?:async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE)\b")
_API_CLIENT_CALL_RE = re.compile(r"""['"](/api/[A-Za-z0-9_/:.-]+)['"]""")
_STATUS_ENUM_RE = re.compile(r"""['"](known|unknown|stale|partial|aborted|pending|failed|error|active|inactive|wrong_[a-z_]+)['"]""")


def _path_matches_any_glob(rel_path: str, globs: Sequence[str]) -> bool:
    norm = _strip_dot_slash(rel_path)
    for g in globs or ():
        pat = _strip_dot_slash(str(g).strip())
        if not pat:
            continue
        if "**" not in pat:
            if fnmatch.fnmatchcase(norm, pat):
                return True
        else:
            rx = "^" + re.escape(pat).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*") + "$"
            if re.match(rx, norm):
                return True
    return False


def parse_inline_exemptions(
    rel_path: str,
    raw_lines: Sequence[str],
    added_line_nums: Set[int],
) -> List[Dict[str, object]]:
    """Parse `// code-guard-allow: <token> -- <reason>` inline exemptions (requires >= 6 non-ws reason chars)."""
    exemptions: List[Dict[str, object]] = []
    for ln in sorted(added_line_nums):
        if not (1 <= ln <= len(raw_lines)):
            continue
        m = INLINE_EXEMPTION_RE.search(raw_lines[ln - 1])
        if not m:
            continue
        token = m.group(1).strip().lower()
        gate_id = ALLOWED_EXEMPTION_TOKENS.get(token)
        if not gate_id:
            continue
        reason = (m.group(2) or "").strip()
        # Legacy `pr-gate-allow: deleted-side-effect` allowed without `-- reason`
        if token != "deleted-side-effect" and len(re.sub(r"\s+", "", reason)) < 6:
            continue
        exemptions.append({
            "gate": gate_id,
            "file": _strip_dot_slash(rel_path),
            "line": ln,
            "token": token,
            "reason": reason,
        })
    return exemptions


def _has_line_exemption(exemptions: Sequence[Dict[str, object]], token: str, lineno: int, *, file_header_ok: bool = False) -> bool:
    for ex in exemptions:
        if str(ex.get("token", "")) != token:
            continue
        ex_ln = int(ex.get("line", -99))  # type: ignore[arg-type]
        if file_header_ok and ex_ln <= 5:
            return True
        if ex_ln in (lineno, lineno - 1):
            return True
    return False


def check_g12_single_file_bloat(
    rel_path: str,
    raw_current: str,
    raw_base: Optional[str],
    *,
    max_lines: int = 800,
    generated_globs: Sequence[str] = (),
    allowlist_globs: Sequence[str] = (),
    exemptions: Sequence[Dict[str, object]] = (),
) -> Optional[Dict[str, object]]:
    """G12: Non-blocking WARN when a new or net-growing non-test, non-generated code file exceeds `max_lines`."""
    if (
        is_test_file(rel_path)
        or is_internal_gate_path(rel_path)
        or is_generated_file(rel_path, generated_globs)
        or Path(rel_path).suffix.lower() not in CODE_EXTS
    ):
        return None
    if _path_matches_any_glob(rel_path, allowlist_globs):
        return None
    if _has_line_exemption(exemptions, "single-file-bloat", 1, file_header_ok=True):
        return None
    cur_lines = len(raw_current.splitlines())
    if cur_lines <= max_lines:
        return None
    if raw_base is not None:
        base_lines = len(raw_base.splitlines())
        if cur_lines <= base_lines:
            return None
    return {
        "gate": "G12_SINGLE_FILE_BLOAT",
        "file": _strip_dot_slash(rel_path),
        "line": 1,
        "message": (
            f"File has {cur_lines} lines (soft limit <= {max_lines}, non-blocking); "
            "consider splitting cohesive sub-modules inside the same PR."
        ),
    }


def check_g13_forbidden_wire_methods(
    rel_path: str,
    script_current: str,
    added_line_nums: Set[int],
    forbidden_rules: Sequence[Dict[str, str]],
    *,
    exemptions: Sequence[Dict[str, object]] = (),
) -> List[Dict[str, object]]:
    """G13: 100% declarative wire-method string literal detector (single/double/backtick quotes; 0 SDK call FP)."""
    if is_test_file(rel_path) or not forbidden_rules or not added_line_nums:
        return []
    comment_stripped_lines = strip_comments_only(script_current).splitlines()
    findings: List[Dict[str, object]] = []
    for rule in forbidden_rules:
        method = str(rule.get("method", "")).strip()
        if not method:
            continue
        pat = re.compile(rf"""(['"`]){re.escape(method)}\1""")
        hits: List[Dict[str, object]] = []
        for ln in sorted(added_line_nums):
            if not (1 <= ln <= len(comment_stripped_lines)):
                continue
            if _has_line_exemption(exemptions, "wire-method", ln):
                continue
            line_txt = comment_stripped_lines[ln - 1]
            if pat.search(line_txt):
                hits.append({"line": ln, "code": line_txt.strip()[:100]})
        if hits:
            repl = str(rule.get("replacement", "")).strip()
            proto = str(rule.get("protocol", "wire")).strip()
            repl_hint = f" Use {repl} instead." if repl else ""
            findings.append({
                "gate": "G13_FORBIDDEN_WIRE_METHOD",
                "file": _strip_dot_slash(rel_path),
                "line": hits[0]["line"],
                "method": method,
                "protocol": proto,
                "message": f"Forbidden wire method literal '{method}' ({proto}) in added code.{repl_hint}",
                "samples": hits[:3],
            })
    return findings


def _split_top_level_args(arg_body: str) -> List[str]:
    args: List[str] = []
    buf: List[str] = []
    p_d = b_d = s_d = 0
    quote: Optional[str] = None
    i = 0
    n = len(arg_body)
    while i < n:
        ch = arg_body[i]
        if quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(arg_body[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
        elif ch == "(":
            p_d += 1
            buf.append(ch)
        elif ch == ")":
            p_d = max(0, p_d - 1)
            buf.append(ch)
        elif ch == "{":
            b_d += 1
            buf.append(ch)
        elif ch == "}":
            b_d = max(0, b_d - 1)
            buf.append(ch)
        elif ch == "[":
            s_d += 1
            buf.append(ch)
        elif ch == "]":
            s_d = max(0, s_d - 1)
            buf.append(ch)
        elif ch == "," and p_d == 0 and b_d == 0 and s_d == 0:
            args.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    if buf:
        args.append("".join(buf).strip())
    return args


def _is_local_relative_var(var_name: str, scope_lines: Sequence[str], call_rel_idx: int) -> bool:
    """Trace local const/let/var declaration in scope to verify it resolves solely to a '/' relative path."""
    if not re.match(r"^[A-Za-z_$][\w$]*$", var_name):
        return False
    decl_re = re.compile(rf"\b(?:const|let|var)\s+{re.escape(var_name)}\s*(?::[^=]+)?=\s*(.+?)(?:;|$)")
    reassign_re = re.compile(rf"(?<![.\w$]){re.escape(var_name)}\s*(?<![=!<>])=(?!=)\s*(.+?)(?:;|$)")
    resolved_rel = False
    for idx in range(0, min(call_rel_idx + 1, len(scope_lines))):
        line = scope_lines[idx]
        m_d = decl_re.search(line)
        if m_d:
            rhs = m_d.group(1).strip()
            if _RELATIVE_LITERAL_RE.match(rhs):
                resolved_rel = True
            else:
                resolved_rel = False
            continue
        m_r = reassign_re.search(line)
        if m_r:
            rhs = m_r.group(1).strip()
            if not _RELATIVE_LITERAL_RE.match(rhs):
                return False
    return resolved_rel


def _enclosing_helper_name(header_ctx: Optional[str]) -> Optional[str]:
    if not header_ctx:
        return None
    m1 = re.search(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\(", header_ctx)
    if m1:
        return m1.group(1)
    m2 = re.search(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=", header_ctx)
    if m2:
        return m2.group(1)
    m3 = re.search(r"(?:^|[\n;])\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\(", header_ctx)
    if m3:
        return m3.group(1)
    return None


def _extract_host_from_url_literal(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("//"):
        url = "https:" + url
    try:
        return (urlsplit(url).hostname or "").strip().lower()
    except ValueError:
        return ""


def check_g14_external_fetch(
    rel_path: str,
    script_current: str,
    added_line_nums: Set[int],
    *,
    generated_globs: Sequence[str] = (),
    safe_fetch_helpers: Sequence[str] = (),
    first_party_api_hosts: Sequence[str] = (),
    allowlist_globs: Sequence[str] = (),
    exemptions: Sequence[Dict[str, object]] = (),
    is_frontend: bool = True,
) -> List[Dict[str, object]]:
    """G14 (`G14a` SSRF/redirect + `G14b` credentials:'omit'): high-precision external fetch guard."""
    if (
        is_test_file(rel_path)
        or is_internal_gate_path(rel_path)
        or is_generated_file(rel_path, generated_globs)
        or not added_line_nums
    ):
        return []
    if _path_matches_any_glob(rel_path, allowlist_globs):
        return []

    comment_only_text = strip_comments_only(script_current)
    comment_only_lines = comment_only_text.splitlines()
    masked_lines = strip_comments_and_strings(script_current).splitlines()
    line_starts: List[int] = [0]
    for i, ch in enumerate(comment_only_text):
        if ch == "\n":
            line_starts.append(i + 1)

    def _pos_to_ln_col(pos: int) -> Tuple[int, int]:
        lo, hi = 0, len(line_starts) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if line_starts[mid] <= pos:
                lo = mid + 1
            else:
                hi = mid - 1
        return hi + 1, pos - line_starts[hi]

    fp_hosts = {h.strip().lower() for h in first_party_api_hosts if h and h.strip()}
    safe_helpers = {h.strip() for h in safe_fetch_helpers if h and h.strip()}
    in_src_api = is_frontend_api_client_path(rel_path)
    hits: List[Dict[str, object]] = []

    # Discover dependency-injected `typeof fetch` aliases (e.g. `activeFetch: typeof fetch`, `const activeFetch = options.fetchImpl || fetch`)
    alias_names: Set[str] = set()
    for am in _FETCH_ALIAS_TYPE_RE.finditer(comment_only_text):
        alias_names.add(am.group(1))
    for am in _FETCH_ALIAS_ASSIGN_RE.finditer(comment_only_text):
        alias_names.add(am.group(1))
    alias_names -= safe_helpers
    alias_names -= {"fetch", "axios", "got", "globalThis", "window"}
    if alias_names:
        alias_alt = "|".join(re.escape(a) for a in sorted(alias_names))
        call_re = re.compile(
            rf"(?:{_FETCH_OR_HTTP_CALL_RE.pattern}|(?<![.\w$])(?:{alias_alt})\s*\()"
        )
    else:
        call_re = _FETCH_OR_HTTP_CALL_RE

    for m in call_re.finditer(comment_only_text):
        ln, col = _pos_to_ln_col(m.start())
        if ln not in added_line_nums:
            continue
        if _has_line_exemption(exemptions, "external-fetch", ln):
            continue

        open_paren = comment_only_text.find("(", m.start())
        if open_paren == -1:
            continue
        arg_body = _extract_balanced_call_args(comment_only_text, open_paren)
        if arg_body is None:
            continue
        args = _split_top_level_args(arg_body)
        if not args:
            continue
        first_arg = args[0].strip()
        second_arg = args[1].strip() if len(args) > 1 else ""
        call_kind = m.group(0).strip().rstrip("(").strip().lower()
        is_axios = "axios" in call_kind
        is_got = call_kind.startswith("got")

        # Determine enclosing function scope via masked_lines (immune to string braces)
        span = _find_enclosing_function_span(masked_lines, ln - 1, col)
        if span is not None:
            o_ln, _, c_ln, _ = span
            scope_lines = comment_only_lines[o_ln:c_ln + 1]
            call_rel_idx = (ln - 1) - o_ln
        else:
            win_start = max(0, (ln - 1) - 24)
            scope_lines = comment_only_lines[win_start:min(len(comment_only_lines), ln + 5)]
            call_rel_idx = (ln - 1) - win_start
        scope_text = "\n".join(scope_lines)

        # Check enclosing function header (safe_fetch_helpers NEVER exempt their own body!)
        enc_header = _find_enclosing_function_header(masked_lines, ln - 1, col)
        enc_name = _enclosing_helper_name(enc_header)
        inside_safe_helper_def = bool(enc_name and enc_name in safe_helpers)

        # If calling a declared safe_fetch_helper directly (outside helper body), skip — note _FETCH_OR_HTTP_CALL_RE
        # matches raw fetch/axios/got, so calls to `safeExternalFetch(...)` already don't match; inside helper body
        # raw `fetch(...)` IS scanned unless it enforces redirect+SSRF guards!

        # Step 0 (1): Local relative path literal / local var / explicit same-origin guard
        if _RELATIVE_LITERAL_RE.match(first_arg):
            continue
        if _is_local_relative_var(first_arg, scope_lines, call_rel_idx) or _is_local_relative_var(
            first_arg, comment_only_lines[:ln], ln - 1
        ):
            continue
        if _SAME_ORIGIN_GUARD_RE.search(scope_text):
            continue

        # Classify URL argument: static literal vs dynamic expression
        m_abs = _ABS_URL_LITERAL_RE.match(first_arg)
        is_static_abs = m_abs is not None
        static_url = m_abs.group(1) if m_abs else ""
        static_host = _extract_host_from_url_literal(static_url) if is_static_abs else ""

        # Step 0 (2): Declared first_party_api_hosts OR fallback ^https://api\. (ONLY when first_party_api_hosts empty)
        opts_blob = second_arg if second_arg else (first_arg if (is_axios and first_arg.startswith("{")) else "")
        explicit_follow = bool(
            _REDIRECT_FOLLOW_FETCH_RE.search(opts_blob)
            or (is_axios and _AXIOS_FOLLOW_REDIRECT_RE.search(opts_blob))
            or (is_got and _GOT_FOLLOW_REDIRECT_RE.search(opts_blob))
        )
        if is_static_abs and not explicit_follow:
            if fp_hosts:
                if static_host in fp_hosts:
                    continue
            else:
                if (
                    _FIRST_PARTY_API_HEURISTIC_RE.match(static_url)
                    and _CRED_INCLUDE_RE.search(opts_blob)
                    and not _UNTRUSTED_MEDIA_HINT_RE.search(static_url)
                ):
                    continue

        # Step 0 (3): Inside `(?:^|/)src/api/` ONLY — simple relative endpoint identifiers
        if (
            in_src_api
            and not is_static_abs
            and not explicit_follow
            and _SRC_API_SAFE_IDENT_RE.match(first_arg)
            and not _EXTERNAL_IDENT_HINT_RE.search(first_arg)
        ):
            continue

        # Check G14a (redirect: manual/error + SSRF sanitizer on dynamic URLs)
        reasons: List[str] = []
        if is_axios:
            has_safe_redirect = bool(_AXIOS_SAFE_REDIRECT_RE.search(opts_blob))
        elif is_got:
            has_safe_redirect = bool(_GOT_SAFE_REDIRECT_RE.search(opts_blob))
        else:
            has_safe_redirect = bool(_REDIRECT_SAFE_FETCH_RE.search(opts_blob))

        if explicit_follow or not has_safe_redirect:
            reasons.append("G14a: missing redirect:'manual'|'error' (or explicit redirect follow)")

        if not is_static_abs:
            # Dynamic non-relative URL (e.g. fetch(dest), fetch(feedUrl), fetch(item.href)):
            # require in-scope URL/SSRF validation even when redirect:'manual' is present!
            has_ssrf_guard = bool(_URL_SSRF_SANITIZER_RE.search(scope_text))
            if not has_ssrf_guard:
                reasons.append("G14a: dynamic external URL lacks in-scope URL/SSRF validation")

        # Check G14b (credentials:'omit' on frontend untrusted/third-party external fetch)
        if is_frontend and not is_axios and not is_got:
            # Exempt ONLY configured first_party_api_hosts (or fallback ^https://api. when unconfigured, already skipped)
            if not _CRED_OMIT_RE.search(opts_blob):
                reasons.append("G14b: frontend external fetch missing credentials:'omit'")

        if reasons:
            suffix = " [inside safe_fetch_helper body]" if inside_safe_helper_def else ""
            hits.append({
                "line": ln,
                "code": comment_only_lines[ln - 1].strip()[:100],
                "reasons": reasons,
                "sub_checks": sorted({r.split(":", 1)[0] for r in reasons}),
                "note": suffix.strip(),
            })

    if not hits:
        return []
    sub_all = sorted({sc for h in hits for sc in h["sub_checks"]})  # type: ignore[union-attr]
    return [{
        "gate": "G14_EXTERNAL_FETCH_NO_REDIRECT",
        "file": _strip_dot_slash(rel_path),
        "line": hits[0]["line"],
        "sub_checks": sub_all,
        "message": (
            f"External/dynamic HTTP fetch ({', '.join(sub_all)}) at {len(hits)} spot(s) lacks redirect/SSRF "
            "or credentials:'omit' guard; validate URL & set redirect:'manual' or register first_party_api_hosts."
        ),
        "samples": [{"line": h["line"], "code": h["code"], "reasons": h["reasons"]} for h in hits[:3]],
    }]


def _has_effective_assertion(text: str) -> bool:
    """Return True iff `text` contains at least one non-tautological `expect(...)` / `assert(...)` call."""
    cleaned = _TAUTOLOGY_EXPECT_RE.sub("", text)
    cleaned = _TAUTOLOGY_ASSERT_RE.sub("", cleaned)
    return bool(_ANY_ASSERTION_RE.search(cleaned))


def check_g15_test_silent_return_guard(
    rel_path: str,
    script_current: str,
    added_line_nums: Set[int],
    *,
    allowlist_globs: Sequence[str] = (),
    exemptions: Sequence[Dict[str, object]] = (),
) -> List[Dict[str, object]]:
    """G15: Dual-pipeline test-block scanner catching silent early returns, tautologies, and conditional-only asserts."""
    if not is_test_file(rel_path) or not added_line_nums:
        return []
    if _path_matches_any_glob(rel_path, allowlist_globs):
        return []

    masked_lines = strip_comments_and_strings(script_current).splitlines()
    comment_only_lines = strip_comments_only(script_current).splitlines()
    blocks = _iter_test_blocks(masked_lines)
    if not blocks:
        return []

    spots: List[Dict[str, object]] = []
    for start_ln, end_ln, kind in blocks:
        block_added = [ln for ln in added_line_nums if start_ln <= ln <= end_ln]
        if not block_added:
            continue
        if any(_has_line_exemption(exemptions, "test-early-return", ln) for ln in block_added):
            continue

        # Slice comment_only_lines for tautology string detection, masked_lines for brace depth
        body_comment_lines = comment_only_lines[start_ln - 1:end_ln]
        body_masked_lines = masked_lines[start_ln - 1:end_ln]
        body_text = "\n".join(body_comment_lines)

        # Detect tautological pseudo-assertions on added lines
        for ln in sorted(block_added):
            if 1 <= ln <= len(comment_only_lines):
                line_c = comment_only_lines[ln - 1]
                if _TAUTOLOGY_EXPECT_RE.search(line_c) or _TAUTOLOGY_ASSERT_RE.search(line_c):
                    spots.append({
                        "line": ln,
                        "kind": f"{kind}:tautology",
                        "code": line_c.strip()[:100],
                    })

        # Walk top-level statements inside callback body (depth 0 = outer test block `{ ... }`)
        # Track brace depth relative to test block opening `{` on start_ln.
        rel_depth = 0
        opened = False
        unconditional_asserts = 0
        conditional_asserts = 0
        i = 0
        n_blk = len(body_masked_lines)
        while i < n_blk:
            m_line = body_masked_lines[i]
            c_line = body_comment_lines[i]
            cur_ln = start_ln + i

            # Before updating depth for this line, check top-level `if (...)` at rel_depth == 1
            if opened and rel_depth == 1:
                m_if = re.match(r"^\s*if\s*\(", m_line)
                if m_if:
                    # Collect full `if (...) { ... }` or single-line `if (...) return;`
                    if_start = i
                    # Find closing `)` of condition
                    p_d = 0
                    cond_done_line = i
                    cond_done_col = 0
                    found_cond = False
                    for j in range(i, min(n_blk, i + 10)):
                        for ci, ch in enumerate(body_masked_lines[j]):
                            if j == i and ci < m_if.start():
                                continue
                            if ch == "(":
                                p_d += 1
                            elif ch == ")":
                                p_d -= 1
                                if p_d == 0:
                                    cond_done_line = j
                                    cond_done_col = ci + 1
                                    found_cond = True
                                    break
                        if found_cond:
                            break
                    if found_cond:
                        tail = body_masked_lines[cond_done_line][cond_done_col:].strip()
                        if tail.startswith("{"):
                            # Multi-line or inline braced `if (...) { ... }`
                            b_d = 0
                            if_end = cond_done_line
                            started_b = False
                            for j in range(cond_done_line, n_blk):
                                seg = body_masked_lines[j][cond_done_col:] if j == cond_done_line else body_masked_lines[j]
                                for ch in seg:
                                    if ch == "{":
                                        b_d += 1
                                        started_b = True
                                    elif ch == "}":
                                        b_d -= 1
                                        if started_b and b_d == 0:
                                            if_end = j
                                            break
                                if started_b and b_d == 0:
                                    break
                            branch_comment = "\n".join(body_comment_lines[if_start:if_end + 1])
                            branch_masked = "\n".join(body_masked_lines[if_start:if_end + 1])
                            has_ret = bool(re.search(r"\breturn\b", branch_masked))
                            branch_eff_assert = _has_effective_assertion(branch_comment)
                            if branch_eff_assert:
                                conditional_asserts += 1
                            if has_ret and not branch_eff_assert and unconditional_asserts == 0:
                                spots.append({
                                    "line": start_ln + if_start,
                                    "kind": f"{kind}:silent-early-return",
                                    "code": body_comment_lines[if_start].strip()[:100],
                                })
                            i = if_end + 1
                            continue
                        else:
                            # Single-line `if (...) return;` (or next-line indented `return;`)
                            single_txt = tail
                            next_i = cond_done_line
                            if not single_txt and cond_done_line + 1 < n_blk:
                                next_i = cond_done_line + 1
                                single_txt = body_masked_lines[next_i].strip()
                            single_comment = body_comment_lines[next_i]
                            if _has_effective_assertion(single_comment):
                                conditional_asserts += 1
                            elif re.search(r"\breturn\b", single_txt) and unconditional_asserts == 0:
                                spots.append({
                                    "line": start_ln + if_start,
                                    "kind": f"{kind}:silent-early-return",
                                    "code": body_comment_lines[if_start].strip()[:100],
                                })
                            i = next_i + 1
                            continue

                if _has_effective_assertion(c_line):
                    unconditional_asserts += 1
            elif opened and rel_depth > 1:
                # Top-level `if (...)` branches are already tallied in `conditional_asserts` above;
                # nested blocks like `for (const tc of CASES)` / `try { ... } finally {}` / `act(...)` count as effective.
                if _has_effective_assertion(c_line):
                    unconditional_asserts += 1

            for ch in m_line:
                if ch == "{":
                    rel_depth += 1
                    opened = True
                elif ch == "}":
                    rel_depth = max(0, rel_depth - 1)
            i += 1

        if conditional_asserts > 0 and unconditional_asserts == 0:
            spots.append({
                "line": block_added[0],
                "kind": f"{kind}:conditional-only-assertions",
                "code": comment_only_lines[block_added[0] - 1].strip()[:100],
            })

    if not spots:
        return []
    # Deduplicate by (line, kind)
    dedup: List[Dict[str, object]] = []
    seen: Set[Tuple[int, str]] = set()
    for sp in spots:
        k = (int(sp["line"]), str(sp["kind"]))  # type: ignore[arg-type]
        if k not in seen:
            seen.add(k)
            dedup.append(sp)
    return [{
        "gate": "G15_TEST_SILENT_RETURN_GUARD",
        "file": _strip_dot_slash(rel_path),
        "line": dedup[0]["line"],
        "message": (
            f"Test block has {len(dedup)} silent early-return, tautological, or conditional-only assertion pattern(s); "
            "assert preconditions unconditionally before returning."
        ),
        "samples": dedup[:3],
    }]


def classify_risk_domains(
    changed_files: Sequence[str],
    by_file: Dict[str, Dict[str, object]],
    *,
    diff_matched_domains: Sequence[str] = (),
    stack_tags: Sequence[str] = (),
    generated_globs: Sequence[str] = (),
    g13_hits: bool = False,
    g14_hits: bool = False,
    first_party_api_hosts: Sequence[str] = (),
    safe_fetch_helpers: Sequence[str] = (),
) -> Dict[str, object]:
    """Classify PR changes into universal risk domains + precise non-noisy escalation triggers."""
    domains: Set[str] = set()
    stack_set = {str(t).strip().lower() for t in stack_tags}
    is_node_backend = bool(stack_set & {"node-backend", "prisma", "postgres", "redis", "sqlite"})

    backend_server_handler = False
    auth_policy_hit = False
    cache_files: Set[str] = set()
    cache_key_const_changed = False
    new_external_client = False
    db_migration_hit = False

    for d in diff_matched_domains:
        if d:
            domains.add(str(d))

    for raw_f in changed_files:
        f = _strip_dot_slash(raw_f)
        if is_test_file(f) or is_internal_gate_path(f) or is_generated_file(f, generated_globs):
            continue
        hunks = by_file.get(f) or {}
        added_raw = "\n".join(l for _, l in (hunks.get("added") or []))  # type: ignore[misc]
        added_clean = strip_comments_only(added_raw) if added_raw else ""

        if AUTH_PAYMENT_PATH_RE.search(f):
            domains.add("auth-payment")
        if AUTH_POLICY_PATH_RE.search(f):
            domains.add("auth-payment")
            auth_policy_hit = True
        if added_clean and _AUTH_KW_RE.search(added_clean) and not AUTH_PAYMENT_PATH_RE.search(f):
            domains.add("auth-payment")
            auth_policy_hit = True

        # Backend handlers (routes/controllers/handlers/workers/server/api/) + Next.js app/api & pages/api
        if is_server_handler_path(f):
            is_next_api = bool(re.search(r"(?:^|/)(?:app|pages)/api/", f, re.IGNORECASE))
            if (is_node_backend or is_next_api) and (
                _SERVER_WRITE_OR_AUTH_RE.search(added_clean) or _AUTH_KW_RE.search(added_clean)
            ):
                domains.add("auth-payment")
                backend_server_handler = True

        if g13_hits or g14_hits or re.search(r"\b(?:fetch|axios|got|undici|WebSocket)\b", added_clean):
            domains.add("fetch-network")

        # Non-standard external client addition (axios/undici/got/node-fetch/http.request/https.request/WebSocket)
        if added_clean and _EXTRA_EXT_CLIENT_RE.search(added_clean):
            # Ignore safe_fetch_helpers calls or same-origin relative literal calls
            if not _SAME_ORIGIN_GUARD_RE.search(added_clean) and not any(
                h in added_clean for h in safe_fetch_helpers
            ):
                if not (first_party_api_hosts and any(host in added_clean.lower() for host in first_party_api_hosts)):
                    new_external_client = True

        if _CACHE_PATH_RE.search(f) or (added_clean and _CACHE_CODE_RE.search(added_clean)):
            domains.add("cache-storage")
            cache_files.add(f)
        if added_clean and _CACHE_KEY_CONST_RE.search(added_clean):
            domains.add("cache-storage")
            cache_key_const_changed = True

        if (
            APP_ENTRY_PATH_RE.search(f)
            or ROUTER_PATH_RE.search(f)
            or BUILD_CONFIG_PATH_RE.search(f)
            or I18N_INIT_PATH_RE.search(f)
        ):
            domains.add("build-router")

        if DB_MIGRATION_PATH_RE.search(f) or (added_clean and _DB_SQL_RE.search(added_clean)):
            domains.add("db-migration")
            db_migration_hit = True

    cache_storage_escalation = cache_key_const_changed or (len(cache_files) >= 2)
    return {
        "risk_domains": sorted(domains),
        "backend_server_handler": backend_server_handler,
        "auth_policy_hit": auth_policy_hit,
        "cache_storage_escalation": cache_storage_escalation,
        "new_external_client": new_external_client,
        "db_migration_hit": db_migration_hit,
    }


def _bounded_git_grep_callers(
    repo: Path,
    symbol: str,
    exclude_file: str,
    cur_ref: Optional[str],
    *,
    max_hits: int = 5,
) -> List[Dict[str, str]]:
    """Bounded read-only `git grep` locating cross-module callers of `symbol`."""
    if not symbol or len(symbol) < 3:
        return []
    args = ["grep", "-n", "-F", "-w", symbol]
    if cur_ref and cur_ref != "WORKTREE":
        args.append(cur_ref)
    rc, out, _ = git_run(repo, *args)
    if rc != 0 or not out:
        return []
    callers: List[Dict[str, str]] = []
    norm_excl = _strip_dot_slash(exclude_file)
    for line in out.splitlines():
        # Format with ref: `<ref>:<path>:<ln>:<text>` ; worktree: `<path>:<ln>:<text>`
        parts = line.split(":", 3) if (cur_ref and cur_ref != "WORKTREE") else line.split(":", 2)
        if cur_ref and cur_ref != "WORKTREE":
            if len(parts) < 4:
                continue
            rel_p, ln_s, snippet = _strip_dot_slash(parts[1]), parts[2], parts[3]
        else:
            if len(parts) < 3:
                continue
            rel_p, ln_s, snippet = _strip_dot_slash(parts[0]), parts[1], parts[2]
        if rel_p == norm_excl or is_test_file(rel_p) or is_internal_gate_path(rel_p):
            continue
        if Path(rel_p).suffix.lower() not in CODE_EXTS:
            continue
        callers.append({"symbol": symbol, "caller": f"{rel_p}:{ln_s}", "snippet": snippet.strip()[:120]})
        if len(callers) >= max_hits:
            break
    return callers


def extract_shared_contract_digest(
    repo: Path,
    changed_files: Sequence[str],
    by_file: Dict[str, Dict[str, object]],
    reader: RepoReader,
    cur_ref: Optional[str],
    *,
    internal_config_files: Sequence[str] = (),
    generated_globs: Sequence[str] = (),
    include_full_pr_index: bool = False,
    renamed_new_paths: Sequence[str] = (),
) -> Dict[str, object]:
    """Extract scoped shared-contract changes, body-only modified exports + callers, and full-PR symbol/API index."""
    items: List[Dict[str, str]] = []
    modified_exports_body_only: List[Dict[str, str]] = []
    downstream_callers: List[Dict[str, str]] = []
    cross_file_symbol_index: List[Dict[str, object]] = []
    api_routes: List[Dict[str, object]] = []
    truncated = False

    cfg_list = sorted(set(_strip_dot_slash(c) for c in internal_config_files if c))
    for cfg in cfg_list:
        items.append({"file": cfg, "kind": "internal_config_policy", "change": f"modified {cfg}"})

    renamed_set = {_strip_dot_slash(p) for p in renamed_new_paths}
    body_candidates: List[Tuple[str, str]] = []

    for raw_f in changed_files:
        f = _strip_dot_slash(raw_f)
        if is_test_file(f) or is_internal_gate_path(f) or is_generated_file(f, generated_globs):
            continue
        if _UTILS_LEAF_RE.search(f) and not _SHARED_CONTRACT_DIR_RE.search(f):
            continue
        # Exclude purely moved files with no logic edits from contract churn
        hunks = by_file.get(f) or {}
        added_tuples: List[Tuple[int, str]] = list(hunks.get("added") or [])  # type: ignore[arg-type]
        removed_lines: List[str] = list(hunks.get("removed") or [])  # type: ignore[arg-type]
        is_contract_scope = bool(_SHARED_CONTRACT_DIR_RE.search(f) or DB_MIGRATION_PATH_RE.search(f))
        if f in renamed_set and not added_tuples and not removed_lines:
            continue

        # 1. Scoped contract signature/schema items
        if is_contract_scope:
            for _, line in added_tuples:
                if is_pure_barrel_reexport_line(f, line):
                    continue
                stripped = strip_comments_only(line).strip()
                m_exp = _EXPORT_DECL_RE.match(stripped)
                if m_exp:
                    kind_kw = m_exp.group(1)
                    item_kind = "type_enum" if kind_kw in ("type", "interface", "enum") else "shared_export_signature"
                    if len(items) < 40:
                        items.append({"file": f, "kind": item_kind, "change": f"+ {stripped[:140]}"})
                    else:
                        truncated = True
            for line in removed_lines:
                if is_pure_barrel_reexport_line(f, line):
                    continue
                stripped = strip_comments_only(line).strip()
                if _EXPORT_DECL_RE.match(stripped):
                    if len(items) < 40:
                        items.append({"file": f, "kind": "removed_export_signature", "change": f"- {stripped[:140]}"})
                    else:
                        truncated = True

            # Check body-only modifications inside existing exported functions in core/services/shared
            raw_cur = reader.read(cur_ref, f) if cur_ref is not None else reader.read(None, f)
            if raw_cur and added_tuples:
                masked_lines = strip_comments_and_strings(raw_cur).splitlines()
                raw_lines = raw_cur.splitlines()
                seen_syms: Set[str] = set()
                for ln, _ in added_tuples[:30]:
                    if not (1 <= ln <= len(masked_lines)):
                        continue
                    cur_line_clean = strip_comments_only(raw_lines[ln - 1]).strip() if ln <= len(raw_lines) else ""
                    m_sym = _EXPORT_DECL_RE.match(cur_line_clean)
                    if m_sym and m_sym.group(1) in ("function", "const", "class"):
                        sym = m_sym.group(2)
                    else:
                        sym = ""
                        hdr = _find_enclosing_function_header(masked_lines, ln - 1, 0)
                        if hdr:
                            hdr_lines = hdr.splitlines()
                            kept: List[str] = []
                            for h_i in range(len(hdr_lines) - 1, -1, -1):
                                hl = hdr_lines[h_i]
                                if h_i < len(hdr_lines) - 1 and hl.rstrip().endswith(("}", ";")):
                                    break
                                kept.append(hl)
                            hdr_decl = "\n".join(reversed(kept))
                            m_h = re.search(
                                r"\bexport\s+(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)",
                                hdr_decl,
                            )
                            if not m_h:
                                m_h = re.search(r"\bexport\s+const\s+([A-Za-z_$][\w$]*)\s*=", hdr_decl)
                            if m_h:
                                sym = m_h.group(1)
                    if sym and sym not in seen_syms:
                        seen_syms.add(sym)
                        body_candidates.append((f, sym))

        # 2. Full-PR cross-file symbol index & API routes (for sharded / batched_sharded synthesis)
        if include_full_pr_index and Path(f).suffix.lower() in CODE_EXTS:
            raw_cur = reader.read(cur_ref, f) if cur_ref is not None else reader.read(None, f)
            if raw_cur:
                clean_full = strip_comments_only(raw_cur)
                exports = []
                for ln_txt in clean_full.splitlines():
                    me = _EXPORT_DECL_RE.match(ln_txt.strip())
                    if me:
                        exports.append(me.group(2))
                status_enums = sorted(set(_STATUS_ENUM_RE.findall(clean_full)))[:8]
                state_keys = sorted(set(re.findall(r"\b[A-Z][A-Z0-9_]{3,}(?:_KEY|_CACHE|_V\d+|_PREFIX)\b", clean_full)))[:6]
                if (exports or status_enums or state_keys) and len(cross_file_symbol_index) + len(api_routes) < 60:
                    cross_file_symbol_index.append({
                        "file": f,
                        "exports": exports[:8],
                        "status_enums": status_enums,
                        "state_keys": state_keys,
                    })
                elif exports or status_enums or state_keys:
                    truncated = True

                # Server API route definitions
                if is_server_handler_path(f):
                    for mr in _API_ROUTE_DEF_RE.finditer(clean_full):
                        if len(cross_file_symbol_index) + len(api_routes) < 60:
                            api_routes.append({"file": f, "method": mr.group(1).upper(), "path": mr.group(2)})
                        else:
                            truncated = True
                    for mn in _NEXT_ROUTE_EXPORT_RE.finditer(clean_full):
                        if len(cross_file_symbol_index) + len(api_routes) < 60:
                            api_routes.append({"file": f, "method": mn.group(1).upper(), "path": f})
                        else:
                            truncated = True
                elif is_frontend_api_client_path(f):
                    calls = sorted(set(_API_CLIENT_CALL_RE.findall(clean_full)))[:8]
                    if calls:
                        if len(cross_file_symbol_index) + len(api_routes) < 60:
                            api_routes.append({"file": f, "calls": calls})
                        else:
                            truncated = True

    # Bound git grep to <= 5 symbols x <= 5 callers; only record body-only export if it has cross-module callers
    for f, sym in body_candidates[:5]:
        callers = _bounded_git_grep_callers(repo, sym, f, cur_ref, max_hits=5)
        if callers:
            modified_exports_body_only.append({"file": f, "symbol": sym})
            downstream_callers.extend(callers)

    return {
        "internal_config_files": cfg_list,
        "items": items[:40],
        "modified_exports_body_only": modified_exports_body_only,
        "downstream_callers": downstream_callers[:25],
        "cross_file_symbol_index": cross_file_symbol_index,
        "api_routes": api_routes,
        "truncated": truncated,
    }


def _find_paired_files(
    target_files: Sequence[str],
    changed_files: Sequence[str],
) -> List[str]:
    """Find source <-> test paired files within `changed_files` by matching stem."""
    stems: Set[str] = set()
    for tf in target_files:
        name = Path(_strip_dot_slash(tf)).name
        stem = re.sub(r"(?:\.(?:test|spec))?\.[cm]?[jt]sx?$", "", name, flags=re.IGNORECASE).lower()
        if stem and stem != "index":
            stems.add(stem)
    if not stems:
        return []
    target_set = {_strip_dot_slash(x) for x in target_files}
    paired: List[str] = []
    for cf in changed_files:
        norm = _strip_dot_slash(cf)
        if norm in target_set:
            continue
        name = Path(norm).name
        stem = re.sub(r"(?:\.(?:test|spec))?\.[cm]?[jt]sx?$", "", name, flags=re.IGNORECASE).lower()
        if stem in stems:
            paired.append(norm)
    return sorted(set(paired))


def compute_audit_sharding(
    *,
    tier: str,
    tier_reasons: Sequence[str],
    audit_mode: bool,
    changed_files: Sequence[str],
    internal_config_files: Sequence[str],
    by_file: Dict[str, Dict[str, object]],
    non_test_code_files: int,
    non_test_loc: int,
    non_ui_logic_loc: int,
    touched_packages: Sequence[str],
    rename_only_stats: Dict[str, object],
    warnings: Sequence[Dict[str, object]],
    exemptions: Sequence[Dict[str, object]],
    risk_info: Dict[str, object],
    diff_matched_domains: Sequence[str],
    shared_contract_digest: Dict[str, object],
    test_assertion_net_delta: int,
    has_g6_error: bool = False,
    incremental_info: Optional[Dict[str, object]] = None,
) -> Dict[str, object]:
    """Deterministic control-plane decision tree (Steps 0b -> 1 -> 2 -> 3)."""
    if not changed_files and not internal_config_files:
        return {
            "recommended": False,
            "mode": "none",
            "profile": "none",
            "scope": "none",
            "escalation_reason": [],
            "reasons": ["empty_diff"],
            "metrics": {
                "non_test_code_files": 0,
                "non_test_loc": 0,
                "non_ui_logic_loc": 0,
                "touched_packages": [],
            },
            "shards": [],
            "batches": [],
            "targeted_context": None,
            "incremental": None,
        }

    config_modified = bool(internal_config_files)
    escalation_signals: List[str] = []
    flagged_files: Set[str] = set()

    escalating_warn_gates = {
        "G4_DELETED_IMPORT_SIDE_EFFECT",
        "G4_DELETED_BARE_IMPORT_SIDE_EFFECT",
        "G9_SUPPRESSION_COMMENT",
        "G11_FLOAT_DECIMAL_SCALING",
        "G13_FORBIDDEN_WIRE_METHOD",
        "G14_EXTERNAL_FETCH_NO_REDIRECT",
        "G15_TEST_SILENT_RETURN_GUARD",
    }
    for w in warnings:
        g = str(w.get("gate", ""))
        if g in escalating_warn_gates:
            if g not in escalation_signals:
                escalation_signals.append(g)
            wf = str(w.get("file", "")).strip()
            if wf:
                flagged_files.add(_strip_dot_slash(wf))

    # Non-G12 new inline exemptions (explicitly exclude single-file-bloat!)
    non_g12_exemptions = [e for e in exemptions if str(e.get("token", "")) != "single-file-bloat"]
    if non_g12_exemptions:
        escalation_signals.append("non_g12_inline_exemption")
        for ex in non_g12_exemptions:
            ef = str(ex.get("file", "")).strip()
            if ef:
                flagged_files.add(_strip_dot_slash(ef))

    if config_modified:
        escalation_signals.append("config_tamper_guard")

    has_contract = bool(
        (shared_contract_digest.get("items") or [])
        or (shared_contract_digest.get("modified_exports_body_only") or [])
    )
    if has_contract:
        escalation_signals.append("shared_contract_digest")
        for it in (shared_contract_digest.get("items") or []):
            if isinstance(it, dict) and it.get("file"):
                flagged_files.add(_strip_dot_slash(str(it["file"])))
        for mb in (shared_contract_digest.get("modified_exports_body_only") or []):
            if isinstance(mb, dict) and mb.get("file"):
                flagged_files.add(_strip_dot_slash(str(mb["file"])))

    for dom in diff_matched_domains:
        sig = f"diff_matched_domain:{dom}"
        if sig not in escalation_signals:
            escalation_signals.append(sig)

    if risk_info.get("db_migration_hit"):
        escalation_signals.append("db_migration")
    if risk_info.get("auth_policy_hit"):
        escalation_signals.append("auth_policy")
    if risk_info.get("backend_server_handler"):
        escalation_signals.append("backend_server_handler")
    if risk_info.get("cache_storage_escalation"):
        escalation_signals.append("cache_storage_escalation")
    if risk_info.get("new_external_client"):
        escalation_signals.append("new_external_client")
    if test_assertion_net_delta < 0:
        escalation_signals.append("test_assertion_net_delta_negative")
        for cf in changed_files:
            if is_test_file(cf):
                flagged_files.add(_strip_dot_slash(cf))

    metrics = {
        "non_test_code_files": non_test_code_files,
        "non_test_loc": non_test_loc,
        "non_ui_logic_loc": non_ui_logic_loc,
        "touched_packages": sorted(set(touched_packages)) or ["."],
    }

    is_rename_only = bool(rename_only_stats.get("is_rename_only"))
    non_import_logic_loc = int(rename_only_stats.get("non_import_logic_loc", 0))  # type: ignore[arg-type]
    touched_sens_entry = bool(rename_only_stats.get("touched_sensitive_or_entry"))

    # Step 1: Pure rename downgrade & T2_LITE priority check (Mode A only)
    if not audit_mode and is_rename_only and non_test_code_files > 12 and not escalation_signals:
        if non_import_logic_loc == 0 and not touched_sens_entry:
            return {
                "recommended": False,
                "mode": "none",
                "profile": "none",
                "scope": "none",
                "escalation_reason": [],
                "reasons": ["pure_rename_refactor_downgraded_to_T1"],
                "metrics": metrics,
                "shards": [],
                "batches": [],
                "targeted_context": None,
                "incremental": None,
                "effective_tier_override": "T1",
            }
        if non_import_logic_loc <= 60:
            return {
                "recommended": True,
                "mode": "single",
                "profile": "T2_LITE",
                "scope": "full_pr",
                "escalation_reason": [],
                "reasons": [
                    f"pure_rename_with_minor_edits (non_import_logic_loc={non_import_logic_loc}, sensitive={touched_sens_entry})"
                ],
                "metrics": metrics,
                "shards": ["single_lite_reviewer"],
                "batches": [],
                "targeted_context": None,
                "incremental": None,
            }

    # T2_LITE sensitive-path small fix (only when T2 was triggered SOLELY by sensitive_path on AUTH_PAYMENT_PATH_RE)
    only_auth_payment_t2 = (
        tier == "T2"
        and len(tier_reasons) == 1
        and str(tier_reasons[0]).startswith("sensitive_path")
        and all(
            (not is_test_file(f)) and (not is_internal_gate_path(f)) and AUTH_PAYMENT_PATH_RE.search(f)
            and not (APP_ENTRY_PATH_RE.search(f) or ROUTER_PATH_RE.search(f) or BUILD_CONFIG_PATH_RE.search(f) or I18N_INIT_PATH_RE.search(f))
            for f in changed_files
            if not is_test_file(f) and not is_internal_gate_path(f)
        )
    )
    if (
        not audit_mode
        and only_auth_payment_t2
        and non_test_loc <= 50
        and non_test_code_files <= 3
        and not has_g6_error
        and not escalation_signals
    ):
        return {
            "recommended": True,
            "mode": "single",
            "profile": "T2_LITE",
            "scope": "full_pr",
            "escalation_reason": [],
            "reasons": [f"t2_lite_sensitive_small_fix (loc={non_test_loc}<=50, files={non_test_code_files}<=3)"],
            "metrics": metrics,
            "shards": ["single_lite_reviewer"],
            "batches": [],
            "targeted_context": None,
            "incremental": None,
        }

    # Step 2: Mode A PRE/T0/T1
    if not audit_mode and tier in ("PRE", "T0", "T1"):
        if config_modified:
            sharded = non_test_loc > 600 or non_test_code_files > 8
            mode = "sharded" if sharded else "single"
            return {
                "recommended": True,
                "mode": mode,
                "profile": "T2_TARGETED",
                "scope": "full_pr",
                "escalation_reason": escalation_signals,
                "reasons": ["config_modified_full_pr_audit"],
                "metrics": metrics,
                "shards": ["shard_a_protocol_truth", "shard_b_security_concurrency", "shard_c_test_compat"]
                if sharded
                else ["single_targeted_reviewer"],
                "batches": [],
                "targeted_context": None,
                "incremental": None,
            }

        if escalation_signals:
            if non_test_loc > 300:
                sharded = non_test_loc > 600 or non_test_code_files > 8
                mode = "sharded" if sharded else "single"
                return {
                    "recommended": True,
                    "mode": mode,
                    "profile": "T2_TARGETED",
                    "scope": "full_pr",
                    "escalation_reason": escalation_signals,
                    "reasons": [f"t2_targeted_widened_full_pr (non_test_loc={non_test_loc} > 300)"],
                    "metrics": metrics,
                    "shards": ["shard_a_protocol_truth", "shard_b_security_concurrency", "shard_c_test_compat"]
                    if sharded
                    else ["single_targeted_reviewer"],
                    "batches": [],
                    "targeted_context": None,
                    "incremental": None,
                }
            if escalation_signals == ["non_g12_inline_exemption"]:
                return {
                    "recommended": True,
                    "mode": "single",
                    "profile": "T2_TARGETED",
                    "scope": "inline_exemption_only",
                    "escalation_reason": escalation_signals,
                    "reasons": ["ad_hoc_inline_exemption_sanity_check"],
                    "metrics": metrics,
                    "shards": ["single_exemption_verifier"],
                    "batches": [],
                    "targeted_context": {
                        "flagged_hunks": sorted(flagged_files),
                        "paired_files": [],
                        "downstream_callers": [],
                    },
                    "incremental": None,
                }
            # Lean flagged_hunks_only (<= 300L): pair source <-> test for G13, G15/test-delta, AND diff_matched_domains!
            pair_seeds = set(flagged_files)
            if diff_matched_domains:
                for cf in changed_files:
                    if not is_internal_gate_path(cf) and not is_test_file(cf):
                        pair_seeds.add(_strip_dot_slash(cf))
            paired = _find_paired_files(sorted(pair_seeds), changed_files)
            return {
                "recommended": True,
                "mode": "single",
                "profile": "T2_TARGETED",
                "scope": "flagged_hunks_only",
                "escalation_reason": escalation_signals,
                "reasons": [f"t2_targeted_flagged_hunks ({', '.join(escalation_signals[:4])})"],
                "metrics": metrics,
                "shards": ["single_targeted_reviewer"],
                "batches": [],
                "targeted_context": {
                    "flagged_hunks": sorted(pair_seeds),
                    "paired_files": paired,
                    "downstream_callers": shared_contract_digest.get("downstream_callers", []),
                },
                "incremental": None,
            }

        if non_ui_logic_loc > 400:
            return {
                "recommended": True,
                "mode": "single",
                "profile": "T2_TARGETED",
                "scope": "full_pr",
                "escalation_reason": ["t1_non_ui_logic_ceiling"],
                "reasons": [f"t1_non_ui_logic_loc={non_ui_logic_loc} > 400 (single-agent guard)"],
                "metrics": metrics,
                "shards": ["single_targeted_reviewer"],
                "batches": [],
                "targeted_context": None,
                "incremental": None,
            }

        return {
            "recommended": False,
            "mode": "none",
            "profile": "none",
            "scope": "none",
            "escalation_reason": [],
            "reasons": [f"clean_{tier}_fast_lane"],
            "metrics": metrics,
            "shards": [],
            "batches": [],
            "targeted_context": None,
            "incremental": None,
        }

    # Step 3: Mode A T2_FULL or Mode B
    if not audit_mode and incremental_info and incremental_info.get("eligible"):
        return {
            "recommended": True,
            "mode": "single",
            "profile": "T2_INCREMENTAL",
            "scope": "delta_since_reviewed",
            "escalation_reason": [],
            "reasons": [
                f"incremental_since_reviewed ({incremental_info.get('last_reviewed_sha', '')[:8]}..HEAD, "
                f"prod_delta_loc={incremental_info.get('prod_delta_loc', 0)}<=50)"
            ],
            "metrics": metrics,
            "shards": ["single_incremental_reviewer"],
            "batches": [],
            "targeted_context": None,
            "incremental": incremental_info,
        }

    profile_label = "MODE_B" if audit_mode else "T2_FULL"
    if non_test_loc > 2500:
        # Partition into at most max_batches = 2 batches grouped by sub-package / top-level module
        batches = _build_batches(changed_files, by_file, touched_packages, max_batches=2)
        return {
            "recommended": True,
            "mode": "batched_sharded",
            "profile": profile_label,
            "scope": "full_pr",
            "escalation_reason": escalation_signals,
            "reasons": [f"tier={tier}", f"non_test_loc={non_test_loc} > 2500", f"batches={len(batches)}<=2"],
            "metrics": metrics,
            "shards": ["shard_a_protocol_truth", "shard_b_security_concurrency", "shard_c_test_compat"],
            "batches": batches,
            "targeted_context": None,
            "incremental": None,
        }

    if non_test_loc > 600 or non_test_code_files > 8:
        reasons = [f"tier={tier}"]
        if non_test_loc > 600:
            reasons.append(f"non_test_loc={non_test_loc} > 600")
        if non_test_code_files > 8:
            reasons.append(f"non_test_code_files={non_test_code_files} > 8")
        return {
            "recommended": True,
            "mode": "sharded",
            "profile": profile_label,
            "scope": "full_pr",
            "escalation_reason": escalation_signals,
            "reasons": reasons,
            "metrics": metrics,
            "shards": ["shard_a_protocol_truth", "shard_b_security_concurrency", "shard_c_test_compat"],
            "batches": [],
            "targeted_context": None,
            "incremental": None,
        }

    return {
        "recommended": True,
        "mode": "single",
        "profile": profile_label,
        "scope": "full_pr",
        "escalation_reason": escalation_signals,
        "reasons": [f"tier={tier}", f"non_test_loc={non_test_loc}<=600", f"non_test_code_files={non_test_code_files}<=8"],
        "metrics": metrics,
        "shards": ["single_full_reviewer"],
        "batches": [],
        "targeted_context": None,
        "incremental": None,
    }


def _build_batches(
    changed_files: Sequence[str],
    by_file: Dict[str, Dict[str, object]],
    touched_packages: Sequence[str],
    *,
    max_batches: int = 2,
) -> List[Dict[str, object]]:
    groups: Dict[str, List[str]] = {}
    for raw_f in changed_files:
        f = _strip_dot_slash(raw_f)
        if is_internal_gate_path(f):
            continue
        parts = f.split("/")
        if len(parts) >= 2 and parts[0] in ("apps", "packages", "libs", "web"):
            grp = f"{parts[0]}/{parts[1]}"
        elif len(parts) >= 2 and parts[0] == "src":
            grp = f"src/{parts[1]}"
        else:
            grp = parts[0]
        groups.setdefault(grp, []).append(f)

    def _grp_loc(files: Sequence[str]) -> int:
        tot = 0
        for fn in files:
            h = by_file.get(fn) or {}
            tot += len(h.get("added") or []) + len(h.get("removed") or [])  # type: ignore[arg-type]
        return tot

    sorted_groups = sorted(groups.items(), key=lambda kv: (-_grp_loc(kv[1]), kv[0]))
    if len(sorted_groups) <= 1:
        return [{"batch_id": "batch_1", "modules": [g for g, _ in sorted_groups], "files": sorted(changed_files)}]

    # Greedy 2-way load-balanced merge into at most max_batches = 2
    buckets: List[Dict[str, object]] = [
        {"batch_id": f"batch_{i + 1}", "modules": [], "files": [], "_loc": 0}
        for i in range(min(max_batches, len(sorted_groups)))
    ]
    for grp, gfiles in sorted_groups:
        target = min(buckets, key=lambda b: int(b["_loc"]))  # type: ignore[arg-type]
        target["modules"].append(grp)  # type: ignore[union-attr]
        target["files"].extend(sorted(gfiles))  # type: ignore[union-attr]
        target["_loc"] = int(target["_loc"]) + _grp_loc(gfiles)  # type: ignore[arg-type]

    for b in buckets:
        b.pop("_loc", None)
    return buckets


def _score_hunk_facets(hunk_text: str) -> Tuple[int, int, int]:
    """Score a hunk for Shard A (protocol/money/domain), Shard B (security/concurrency/cache/perf), Shard C (compat/export/test)."""
    low = hunk_text.lower()
    a = 0
    b = 0
    c = 0
    if re.search(r"\b(?:rpc|protocol|amount|balance|decimal|bigint|price|fee|order|payment|transfer|schema|migration|sql)\b", low):
        a += 2
    if re.search(r"\b(?:fetch|redirect|credentials|ssrf|url|sanitize|mutex|lock|abort|signal|retry|backoff|429|cache|storage|redis|timeout|errorboundary|suspense)\b", low):
        b += 2
    if re.search(r"\b(?:export|legacy|adapter|compat|projection|mapper|deprecated|fallback|default|mock|expect|assert)\b", low):
        c += 2
    return a, b, c


def build_shard_file_map(
    *,
    mode: str,
    changed_files: Sequence[str],
    by_file: Dict[str, Dict[str, object]],
    reader: RepoReader,
    cur_ref: Optional[str],
    diff_matched_domains: Sequence[str] = (),
    generated_globs: Sequence[str] = (),
) -> Dict[str, List[Dict[str, object]]]:
    """Assign changed files/hunks to orthogonal shards A/B/C with strict >300L 100% Hunk Union invariant."""
    if mode not in ("sharded", "batched_sharded"):
        return {"A": [], "B": [], "C": []}

    shard_map: Dict[str, List[Dict[str, object]]] = {"A": [], "B": [], "C": []}
    test_files: List[str] = []
    prod_files: List[str] = []

    for raw_f in changed_files:
        f = _strip_dot_slash(raw_f)
        if is_internal_gate_path(f) or is_generated_file(f, generated_globs):
            continue
        if is_test_file(f):
            test_files.append(f)
        else:
            prod_files.append(f)

    # Shard C gets all test files + paired production source slices
    for tf in sorted(test_files):
        shard_map["C"].append({"file": tf, "role": "primary", "line_ranges": ["all_hunks"], "symbols": []})

    paired_prod = set(_find_paired_files(test_files, prod_files))
    for pf in sorted(paired_prod):
        hunks = by_file.get(pf) or {}
        ranges = [f"{lo}-{hi}" for lo, hi in (hunks.get("hunk_ranges") or [])] or ["all_hunks"]
        shard_map["C"].append({
            "file": pf,
            "role": "paired_source_for_test",
            "line_ranges": ranges[:6],
            "symbols": [],
        })

    has_domain_risk = bool(diff_matched_domains)
    for pf in sorted(prod_files):
        raw_cur = reader.read(cur_ref, pf) if cur_ref is not None else reader.read(None, pf)
        cur_lines = raw_cur.splitlines() if raw_cur else []
        total_lines = len(cur_lines)
        hunks = by_file.get(pf) or {}
        added_tuples: List[Tuple[int, str]] = list(hunks.get("added") or [])  # type: ignore[arg-type]
        hunk_ranges: List[Tuple[int, int]] = list(hunks.get("hunk_ranges") or [])  # type: ignore[arg-type]
        if not hunk_ranges and added_tuples:
            hunk_ranges = [(added_tuples[0][0], added_tuples[-1][0])]

        is_domain_or_money_file = bool(
            AUTH_PAYMENT_PATH_RE.search(pf)
            or DB_MIGRATION_PATH_RE.search(pf)
            or (has_domain_risk and re.search(r"(?:rpc|client|service|core|protocol|balance|order|payment)", pf, re.IGNORECASE))
        )
        default_primary = "A" if is_domain_or_money_file else "B"

        # Multi-responsibility large file (>300L): score each hunk and enforce 100% Hunk Union Invariant!
        if total_lines > 300 and hunk_ranges:
            header_end = min(40, total_lines)
            header_spec = f"1-{header_end}"
            assigned_ranges: Dict[str, List[str]] = {"A": [], "B": [], "C": []}
            for lo, hi in hunk_ranges:
                seg_text = "\n".join(cur_lines[max(0, lo - 1):min(total_lines, hi)])
                sa, sb, sc = _score_hunk_facets(seg_text)
                rng_str = f"{lo}-{hi}"
                placed = False
                if sa >= 2:
                    assigned_ranges["A"].append(rng_str)
                    placed = True
                if sb >= 2:
                    assigned_ranges["B"].append(rng_str)
                    placed = True
                if sc >= 2:
                    assigned_ranges["C"].append(rng_str)
                    placed = True
                # Glue hunk fallback: deterministic assignment to primary shard -> guarantees 100% union!
                if not placed:
                    assigned_ranges[default_primary].append(rng_str)

            for shard_key in ("A", "B", "C"):
                if assigned_ranges[shard_key]:
                    shard_map[shard_key].append({
                        "file": pf,
                        "role": "multi_responsibility",
                        "header_lines": header_spec,
                        "line_ranges": assigned_ranges[shard_key],
                        "symbols": [],
                    })
            continue

        # Focused file (<=300L): primary shard + optional cross_cutting_hunk
        full_added = "\n".join(l for _, l in added_tuples)
        sa, sb, sc = _score_hunk_facets(full_added)
        if sa > sb and sa >= sc:
            primary = "A"
        elif sc > sa and sc > sb and re.search(r"(?:compat|legacy|projection|adapter)", pf, re.IGNORECASE):
            primary = "C"
        else:
            primary = default_primary if (sa == 0 and sb == 0 and sc == 0) else ("B" if sb >= sa else "A")

        shard_map[primary].append({
            "file": pf,
            "role": "primary",
            "line_ranges": ["all_hunks"],
            "symbols": [],
        })
        # Cross-cutting secondary slice if another facet scored high
        if primary != "B" and sb >= 2 and hunk_ranges:
            shard_map["B"].append({
                "file": pf,
                "role": "cross_cutting_hunk",
                "line_ranges": [f"{lo}-{hi}" for lo, hi in hunk_ranges[:4]],
                "symbols": [],
            })
        elif primary != "A" and sa >= 2 and hunk_ranges:
            shard_map["A"].append({
                "file": pf,
                "role": "cross_cutting_hunk",
                "line_ranges": [f"{lo}-{hi}" for lo, hi in hunk_ranges[:4]],
                "symbols": [],
            })

    return shard_map
