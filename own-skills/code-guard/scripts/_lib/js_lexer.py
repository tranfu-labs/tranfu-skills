"""JS/TS/Vue/Svelte lexical & syntactic analysis, tsconfig aliases, imports, side-effect BFS & asset stems (Python 3.9+ stdlib only)."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from _lib.git_env import RepoReader, _find_workspace_package_jsons, _strip_dot_slash

# Top-level module side-effect patterns (excludes ==, ===, !=, !==, <=, >=)
TOP_LEVEL_SIDE_EFFECT_RE = re.compile(
    r"(axios\.defaults\.|interceptors\.(request|response)\.use|"
    r"\.setDefault\(|registerPlugin\(|Object\.defineProperty\(\s*window|"
    r"\bwindow\.[A-Za-z_$][\w$]*\s*(?<![=!<>])=(?!=)|"
    r"\bglobalThis\.[A-Za-z_$][\w$]*\s*(?<![=!<>])=(?!=)|"
    r"\.prototype\.[A-Za-z_$][\w$]*\s*(?<![=!<>])=(?!=))"
)

# Module-root-only side-effect patterns (brace depth == 0 only, prevents false positives inside React/Vue hooks)
TOP_LEVEL_ONLY_SIDE_EFFECT_RE = re.compile(
    r"\b(?:dayjs\.extend|i18n(?:ext)?\.init|(?:window|document|globalThis)\.addEventListener)\s*\("
)

STYLE_OR_TYPE_SPEC_RE = re.compile(
    r"(?:\.(?:css|less|scss|sass|styl|pcss|postcss|svg|png|jpe?g|gif|webp|avif|ico|json)$|(?:^|/)types?(?:/index)?(?:\.[cm]?[jt]s)?$|\.types?(?:\.[cm]?[jt]s)?$)",
    re.IGNORECASE,
)

JSONC_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')

REGEX_PREFIX_KEYWORDS = {
    "return", "case", "throw", "in", "instanceof", "typeof", "void",
    "delete", "do", "else", "of", "yield", "await", "new",
}
REGEX_PREFIX_CHARS = set("([{,;:?=!&|^~*%+-/")

REACT_LAZY_IMPORT_RE = re.compile(
    r"""(?:^|[\n;])\s*import\s+(?!type\b)(?:[A-Za-z_$][\w$]*\s*,\s*)?\{([^}]*)\}\s*from\s*['"]react['"]"""
)

IMPORT_FROM_RE = re.compile(
    r"""(?:^|[\n;])\s*(import\s+(?!['"(])(?:type\s+)?[^;=]*?\bfrom\s+['"]([^'"]+)['"])"""
)
EXPORT_FROM_RE = re.compile(
    r"""(?:^|[\n;])\s*(export\s+(?:type\s+)?(?:\*(?:\s+as\s+[A-Za-z_$][\w$]*)?|\{[^;{}]*\})\s*from\s+['"]([^'"]+)['"])"""
)
BARE_IMPORT_RE = re.compile(r"""(?:^|[\n;])\s*import\s+['"]([^'"]+)['"]""")

LEGACY_ASSET_REF_RE = re.compile(r"([A-Za-z0-9_@~./-]+)\.(png|gif|jpe?g)\b", re.IGNORECASE)
MODERN_ASSET_REF_RE = re.compile(r"([A-Za-z0-9_@~./-]+)\.(?:webp|avif)\b", re.IGNORECASE)

CTRL_KEYWORDS = {"if", "else", "for", "while", "do", "switch", "try", "catch", "finally"}
CTRL_PAREN_KEYWORDS = {"if", "for", "while", "switch"}

OUTER_CATCH_AT_DOT_RE = re.compile(r"^\.\s*catch\s*(?:\?\.\s*)?\(")
OUTER_THEN_AT_DOT_RE = re.compile(r"^\.\s*then\s*(?:\?\.\s*)?\(")


def strip_jsonc_comments(text: str) -> str:
    no_comments = JSONC_TOKEN_RE.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", text)
    return re.sub(r",(\s*[}\]])", r"\1", no_comments)


def parse_jsonc_text(raw: str) -> Dict[str, object]:
    try:
        data = json.loads(strip_jsonc_comments(raw))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def parse_jsonc_file(path: Path) -> Dict[str, object]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        return parse_jsonc_text(raw)
    except OSError:
        return {}


def load_tsconfig_path_aliases(
    repo: Path,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> List[Tuple[str, str, str]]:
    """Parse tsconfig*.json compilerOptions.paths across root and monorepo sub-packages.

    When `reader` is provided with a git ref or `audit_mode=True`, reads strictly via `reader`
    so dirty local tsconfig files never leak into Mode B audits.
    """
    aliases: List[Tuple[str, str, str]] = []
    use_r = reader is not None and (reader.audit_mode or (ref is not None and ref != "WORKTREE"))
    candidate_rels: List[str] = []
    if use_r and reader is not None:
        for glob_pat in (
            "tsconfig*.json",
            "apps/*/tsconfig*.json",
            "packages/*/tsconfig*.json",
            "web/*/tsconfig*.json",
            "libs/*/tsconfig*.json",
        ):
            candidate_rels.extend(reader.glob_paths(glob_pat, ref))
        for pkg_json in _find_workspace_package_jsons(repo, reader=reader, ref=ref):
            pkg_rel_dir = os.path.relpath(str(pkg_json.parent), str(repo)).replace("\\", "/")
            pat = "tsconfig*.json" if pkg_rel_dir in ("", ".") else f"{pkg_rel_dir}/tsconfig*.json"
            candidate_rels.extend(reader.glob_paths(pat, ref))
    else:
        for glob_pat in (
            "tsconfig*.json",
            "apps/*/tsconfig*.json",
            "packages/*/tsconfig*.json",
            "web/*/tsconfig*.json",
            "libs/*/tsconfig*.json",
        ):
            for p in sorted(repo.glob(glob_pat)):
                if p.is_file():
                    candidate_rels.append(os.path.relpath(str(p), str(repo)).replace("\\", "/"))
        for pkg_json in _find_workspace_package_jsons(repo):
            for p in sorted(pkg_json.parent.glob("tsconfig*.json")):
                if p.is_file():
                    candidate_rels.append(os.path.relpath(str(p), str(repo)).replace("\\", "/"))

    seen_rels: Set[str] = set()
    for raw_rel in candidate_rels:
        rel_cfg = _strip_dot_slash(raw_rel)
        if rel_cfg in seen_rels:
            continue
        seen_rels.add(rel_cfg)
        if use_r and reader is not None:
            raw_txt = reader.read(ref, rel_cfg)
            if not raw_txt:
                continue
            data = parse_jsonc_text(raw_txt)
        else:
            cfg_path = repo / rel_cfg
            if not cfg_path.is_file():
                continue
            data = parse_jsonc_file(cfg_path)
        comp = data.get("compilerOptions")
        if not isinstance(comp, dict):
            continue
        paths = comp.get("paths")
        if not isinstance(paths, dict):
            continue
        base_url = str(comp.get("baseUrl", ".")).strip() or "."
        pkg_dir = str(Path(rel_cfg).parent).replace("\\", "/")
        if pkg_dir in ("", "."):
            pkg_dir = "."
        pkg_prefix = "" if pkg_dir == "." else pkg_dir.rstrip("/") + "/"

        for raw_key, raw_targets in paths.items():
            if not isinstance(raw_key, str) or not isinstance(raw_targets, list) or not raw_targets:
                continue
            first_target = str(raw_targets[0]).strip()
            if not first_target:
                continue
            is_wildcard = raw_key.endswith("*")
            target_p = first_target[:-1] if first_target.endswith("*") else first_target
            joined_base = os.path.normpath(os.path.join(pkg_dir, base_url, target_p)).replace("\\", "/")
            if joined_base == ".":
                joined_base = ""
            elif is_wildcard and (first_target.endswith("/*") or not joined_base.endswith("/")):
                if first_target.endswith("/*") and not joined_base.endswith("/"):
                    joined_base += "/"
            aliases.append((pkg_prefix, raw_key, joined_base.lstrip("./")))

    aliases.sort(key=lambda x: (-len(x[0]), -len(x[1])))
    return aliases


def resolve_tsconfig_paths_alias(
    importer_rel: str,
    spec: str,
    aliases: Optional[Sequence[Tuple[str, str, str]]] = None,
    *,
    repo: Optional[Path] = None,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> Optional[str]:
    """Resolve a module specifier via tsconfig compilerOptions.paths."""
    eff_aliases = (
        list(aliases)
        if aliases is not None
        else (load_tsconfig_path_aliases(repo, reader=reader, ref=ref) if repo is not None else [])
    )
    if not eff_aliases or not spec:
        return None
    norm_importer = _strip_dot_slash(importer_rel)
    for pkg_prefix, alias_key, target_p in eff_aliases:
        if pkg_prefix and not norm_importer.startswith(pkg_prefix):
            continue
        if alias_key.endswith("*"):
            prefix = alias_key[:-1]
            if spec.startswith(prefix):
                suffix = spec[len(prefix):]
                return os.path.normpath(target_p + suffix).replace("\\", "/").lstrip("./")
        elif alias_key.endswith("/"):
            if spec.startswith(alias_key):
                suffix = spec[len(alias_key):]
                return os.path.normpath(target_p + suffix).replace("\\", "/").lstrip("./")
        else:
            if spec == alias_key:
                return os.path.normpath(target_p).replace("\\", "/").lstrip("./")
    return None


def _blank_html_comments(code: str) -> str:
    """Replace HTML/SFC `<!-- ... -->` comments with spaces while keeping line numbers."""
    return re.sub(
        r"<!--[\s\S]*?-->",
        lambda m: "".join("\n" if ch == "\n" else " " for ch in m.group(0)),
        code,
    )


def _scan_regex_literal_end(code: str, start: int) -> Optional[int]:
    """If `code[start]` begins a valid single-line JS/TS regex literal `/.../[flags]`, return its exclusive end index."""
    n = len(code)
    if start >= n or code[start] != "/":
        return None
    if start + 1 >= n or code[start + 1] in ("/", "*", "\n", "\r"):
        return None
    j = start + 1
    in_char_class = False
    while j < n:
        c = code[j]
        if c in ("\n", "\r"):
            return None
        if c == "\\":
            if j + 1 >= n or code[j + 1] in ("\n", "\r"):
                return None
            j += 2
            continue
        if c == "[" and not in_char_class:
            in_char_class = True
            j += 1
            continue
        if c == "]" and in_char_class:
            in_char_class = False
            j += 1
            continue
        if c == "/" and not in_char_class:
            j += 1
            while j < n and code[j].isalpha():
                j += 1
            return j
        j += 1
    return None


def strip_comments_only(code: str) -> str:
    """Strip JS/TS (`//`, `/* */`) and HTML (`<!-- -->`) comments while preserving strings, regex literals & line numbers."""
    code = _blank_html_comments(code)
    out: List[str] = []
    i = 0
    n = len(code)
    in_line_comment = False
    in_block_comment = False
    quote: Optional[str] = None
    can_start_regex = True
    prev_was_dot = False

    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                out.append("  ")
                i += 2
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
            continue

        if quote is not None:
            out.append(ch)
            if ch == "\\" and nxt:
                out.append(nxt)
                i += 2
                continue
            if ch == quote or (quote != "`" and ch == "\n"):
                quote = None
                can_start_regex = False
                prev_was_dot = False
            i += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            out.append("  ")
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            out.append("  ")
            i += 2
            continue
        if ch == "/":
            is_jsx_close = i > 0 and code[i - 1] == "<"
            if can_start_regex and not is_jsx_close:
                end_idx = _scan_regex_literal_end(code, i)
                if end_idx is not None:
                    out.append(code[i:end_idx])
                    i = end_idx
                    can_start_regex = False
                    prev_was_dot = False
                    continue
            out.append("/")
            can_start_regex = (not is_jsx_close) and (nxt != ">")
            prev_was_dot = False
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "=" and nxt == ">":
            out.append("=>")
            can_start_regex = True
            prev_was_dot = False
            i += 2
            continue
        if (ch == "+" and nxt == "+") or (ch == "-" and nxt == "-"):
            out.append(ch + nxt)
            can_start_regex = False
            prev_was_dot = False
            i += 2
            continue
        if ch.isalpha() or ch in ("_", "$"):
            j = i + 1
            while j < n and (code[j].isalnum() or code[j] in ("_", "$")):
                j += 1
            word = code[i:j]
            out.append(word)
            can_start_regex = (not prev_was_dot) and (word in REGEX_PREFIX_KEYWORDS)
            prev_was_dot = False
            i = j
            continue
        if ch.isdigit():
            j = i + 1
            while j < n and (code[j].isalnum() or code[j] in ("_", ".")):
                j += 1
            out.append(code[i:j])
            can_start_regex = False
            prev_was_dot = False
            i = j
            continue
        if ch in (" ", "\t", "\r", "\n"):
            out.append(ch)
            i += 1
            continue
        if ch == ".":
            out.append(".")
            can_start_regex = False
            prev_was_dot = True
            i += 1
            continue

        out.append(ch)
        can_start_regex = ch in REGEX_PREFIX_CHARS
        prev_was_dot = False
        i += 1
    return "".join(out)


def strip_comments_and_strings(code: str) -> str:
    """Replace comments (JS/TS + HTML), string contents, and JS regex literals with spaces while keeping 1-to-1 line numbers."""
    code = _blank_html_comments(code)
    out: List[str] = []
    i = 0
    n = len(code)
    in_line_comment = False
    in_block_comment = False
    quote: Optional[str] = None
    tmpl_brace_stack: List[int] = []
    in_template_text = False
    can_start_regex = True
    prev_was_dot = False

    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                out.append("  ")
                i += 2
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
            continue

        if quote is not None:
            if ch == "\\":
                out.append(" ")
                if nxt == "\n":
                    out.append("\n")
                elif nxt:
                    out.append(" ")
                i += 2
                continue
            if ch == quote:
                quote = None
                can_start_regex = False
                prev_was_dot = False
                out.append(" ")
                i += 1
                continue
            if ch == "\n":
                quote = None
                can_start_regex = False
                prev_was_dot = False
                out.append("\n")
                i += 1
                continue
            out.append(" ")
            i += 1
            continue

        if in_template_text:
            if ch == "\\":
                out.append(" ")
                if nxt == "\n":
                    out.append("\n")
                elif nxt:
                    out.append(" ")
                i += 2
                continue
            if ch == "`":
                in_template_text = False
                can_start_regex = False
                prev_was_dot = False
                out.append(" ")
                i += 1
                continue
            if ch == "$" and nxt == "{":
                in_template_text = False
                tmpl_brace_stack.append(1)
                can_start_regex = True
                prev_was_dot = False
                out.append(" {")
                i += 2
                continue
            out.append("\n" if ch == "\n" else " ")
            i += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            out.append("  ")
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            out.append("  ")
            i += 2
            continue
        if ch == "/":
            is_jsx_close = i > 0 and code[i - 1] == "<"
            if can_start_regex and not is_jsx_close:
                end_idx = _scan_regex_literal_end(code, i)
                if end_idx is not None:
                    out.append(" " * (end_idx - i))
                    i = end_idx
                    can_start_regex = False
                    prev_was_dot = False
                    continue
            out.append("/")
            can_start_regex = (not is_jsx_close) and (nxt != ">")
            prev_was_dot = False
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(" ")
            i += 1
            continue
        if ch == "`":
            in_template_text = True
            out.append(" ")
            i += 1
            continue

        if tmpl_brace_stack:
            if ch == "{":
                tmpl_brace_stack[-1] += 1
            elif ch == "}":
                tmpl_brace_stack[-1] -= 1
                if tmpl_brace_stack[-1] == 0:
                    tmpl_brace_stack.pop()
                    in_template_text = True
                    can_start_regex = False
                    prev_was_dot = False
                    out.append("}")
                    i += 1
                    continue

        if ch == "=" and nxt == ">":
            out.append("=>")
            can_start_regex = True
            prev_was_dot = False
            i += 2
            continue
        if (ch == "+" and nxt == "+") or (ch == "-" and nxt == "-"):
            out.append(ch + nxt)
            can_start_regex = False
            prev_was_dot = False
            i += 2
            continue
        if ch.isalpha() or ch in ("_", "$"):
            j = i + 1
            while j < n and (code[j].isalnum() or code[j] in ("_", "$")):
                j += 1
            word = code[i:j]
            out.append(word)
            can_start_regex = (not prev_was_dot) and (word in REGEX_PREFIX_KEYWORDS)
            prev_was_dot = False
            i = j
            continue
        if ch.isdigit():
            j = i + 1
            while j < n and (code[j].isalnum() or code[j] in ("_", ".")):
                j += 1
            out.append(code[i:j])
            can_start_regex = False
            prev_was_dot = False
            i = j
            continue
        if ch in (" ", "\t", "\r", "\n"):
            out.append(ch)
            i += 1
            continue
        if ch == ".":
            out.append(".")
            can_start_regex = False
            prev_was_dot = True
            i += 1
            continue

        out.append(ch)
        can_start_regex = ch in REGEX_PREFIX_CHARS
        prev_was_dot = False
        i += 1

    return "".join(out)


def _extract_comment_only_line(raw_line: str, comment_stripped_line: str) -> str:
    """Extract only comment characters from a line using the 1-to-1 diff against strip_comments_only()."""
    if raw_line == comment_stripped_line:
        return ""
    return "".join(r if r != s else " " for r, s in zip(raw_line, comment_stripped_line))


def extract_sfc_scripts(content: str) -> str:
    """Extract <script> block(s) from .vue/.svelte while preserving 1-based line numbers."""
    lines = content.splitlines()
    out_lines = [""] * len(lines)
    for m in re.finditer(r"<script\b[^>]*>([\s\S]*?)</script>", content, re.IGNORECASE):
        body_start = m.start(1)
        body_text = m.group(1)
        start_line_idx = content.count("\n", 0, body_start)
        body_lines = body_text.splitlines()
        for offset, b_line in enumerate(body_lines):
            idx = start_line_idx + offset
            if 0 <= idx < len(out_lines):
                out_lines[idx] = b_line
    return "\n".join(out_lines)


def extract_react_lazy_idents(comment_stripped_code: str) -> Set[str]:
    """Return local identifier names explicitly imported as `lazy` from `'react'`."""
    idents: Set[str] = set()
    for m in REACT_LAZY_IMPORT_RE.finditer(comment_stripped_code):
        for spec in m.group(1).split(","):
            tok = re.sub(r"\s+", " ", spec).strip()
            if not tok or tok.startswith("type "):
                continue
            m_as = re.match(r"^lazy(?:\s+as\s+([A-Za-z_$][\w$]*))?$", tok)
            if m_as:
                idents.add(m_as.group(1) or "lazy")
    return idents


def _extract_balanced_call_args(text: str, open_paren_pos: int, max_chars: int = 1200) -> str:
    """Return the argument text inside balanced `(...)` starting at `open_paren_pos`."""
    n = min(len(text), open_paren_pos + max_chars)
    if open_paren_pos < 0 or open_paren_pos >= n or text[open_paren_pos] != "(":
        return ""
    depth = 0
    for idx in range(open_paren_pos, n):
        ch = text[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[open_paren_pos + 1:idx]
    return text[open_paren_pos + 1:n]


def _is_ts_type_import_line(line: str) -> bool:
    if re.search(r"\btypeof\s+import\s*\(", line):
        return True
    if re.search(r"\btype\s+[A-Za-z_$][\w$<>,\s]*=\s*.*(?<![.\w$])import\s*\(", line):
        return True
    if re.search(r":\s*(?:typeof\s+)?import\s*\(", line):
        return True
    if re.search(r"(?<![.\w$])import\s*\([^)]*\)\s*\.(?!\s*(?:then|catch|finally)\b)[A-Za-z_$][\w$]*", line):
        return True
    return False


def _is_ts_type_import_at(stripped_lines: Sequence[str], line_idx: int, col_start: int) -> bool:
    """Return True if `import(...)` at (line_idx, col_start) is a TypeScript type-only ImportType."""
    s_line = stripped_lines[line_idx]
    prev_line = stripped_lines[line_idx - 1] if line_idx > 0 else ""
    before_on_line = s_line[:col_start]
    prefix_2l = f"{prev_line}\n{before_on_line}"
    tail_from_import = s_line[col_start:]
    if line_idx + 1 < len(stripped_lines):
        tail_from_import = tail_from_import + "\n" + stripped_lines[line_idx + 1]

    if re.search(r"\btypeof\s*$", prefix_2l):
        return True
    if re.search(r"\btype\s+[A-Za-z_$][\w$<>,\s]*=\s*[^;\n]*$", before_on_line):
        return True
    if re.search(r"(?:(?<!\?):\s*|(?:\bas|\bextends|\bsatisfies)\s+|<\s*)(?:typeof\s+)?$", prefix_2l):
        if (
            re.search(r"\b(?:typeof|as|extends|satisfies)\s*$", prefix_2l)
            or re.search(r"<\s*$", prefix_2l)
            or re.search(r"^\s*import\s*\([^)]*\)\s*\.(?!\s*(?:then|catch|finally)\b)[A-Za-z_$][\w$]*", tail_from_import)
            or re.search(r"(?:\bconst|\blet|\bvar|\bfunction|\binterface|\btype|\)\s*)\s*[^;={]*:\s*$", before_on_line)
        ):
            return True
    if re.search(r"^import\s*\([^)]*\)\s*\.(?!\s*(?:then|catch|finally)\b)[A-Za-z_$][\w$]*", tail_from_import):
        return True
    return False


def is_type_only_import_or_export_stmt(stmt: str) -> bool:
    compact = re.sub(r"\s+", " ", stmt).strip()
    if re.match(r"^(?:import|export)\s+type\b", compact):
        return True
    m_named = re.match(r"^(?:import|export)\s*\{([^}]*)\}\s*from\s*['\"]", compact)
    if m_named:
        parts = [p.strip() for p in m_named.group(1).split(",") if p.strip()]
        if parts and all(re.match(r"^type\s+", p) for p in parts):
            return True
    return False


_is_type_only_import_stmt = is_type_only_import_or_export_stmt


def extract_static_imports(script_code: str) -> Set[str]:
    """Extract runtime static import & re-export module specifiers (single-line AND multiline, skipping type-only)."""
    stripped_comments = strip_comments_only(script_code)
    specs: Set[str] = set()
    for m in IMPORT_FROM_RE.finditer(stripped_comments):
        if not is_type_only_import_or_export_stmt(m.group(1)):
            specs.add(m.group(2))
    for m in EXPORT_FROM_RE.finditer(stripped_comments):
        if not is_type_only_import_or_export_stmt(m.group(1)):
            specs.add(m.group(2))
    for m in BARE_IMPORT_RE.finditer(stripped_comments):
        specs.add(m.group(1))
    return specs


def extract_bare_imports(script_code: str) -> Set[str]:
    """Extract bare side-effect static imports (`import '...'`)."""
    stripped_comments = strip_comments_only(script_code)
    specs: Set[str] = set()
    for m in BARE_IMPORT_RE.finditer(stripped_comments):
        spec = m.group(1).strip()
        if spec:
            specs.add(spec)
    return specs


def _probe_module_with_fn(base: str, probe_fn: Callable[[str], bool]) -> Optional[str]:
    exts = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")
    cands: List[str] = []
    if Path(base).suffix:
        cands.append(base)
        if base.endswith(".js"):
            stem = base[:-3]
            cands.extend([f"{stem}.ts", f"{stem}.tsx", f"{stem}.jsx"])
        elif base.endswith(".jsx"):
            stem = base[:-4]
            cands.extend([f"{stem}.tsx", f"{stem}.ts"])
        elif base.endswith(".mjs"):
            stem = base[:-4]
            cands.extend([f"{stem}.mts", f"{stem}.ts"])
        elif base.endswith(".cjs"):
            stem = base[:-4]
            cands.extend([f"{stem}.cts", f"{stem}.ts"])
    cands.extend(f"{base}{ext}" for ext in exts)
    cands.extend(f"{base}/index{ext}" for ext in exts)
    for c in cands:
        if probe_fn(c):
            return c
    return None


def resolve_local_module(
    importer_rel: str,
    spec: str,
    probe_fn: Callable[[str], bool],
    aliases: Optional[Sequence[Tuple[str, str, str]]] = None,
) -> Optional[str]:
    """Resolve a local relative or alias module specifier using `probe_fn`."""
    norm_imp = _strip_dot_slash(importer_rel)
    raw_base: Optional[str] = None
    if spec.startswith("."):
        parent = Path(norm_imp).parent if norm_imp else Path(".")
        parts: List[str] = []
        for p in (*parent.parts, *spec.split("/")):
            if not p or p == ".":
                continue
            if p == "..":
                if parts:
                    parts.pop()
            else:
                parts.append(p)
        raw_base = "/".join(parts) if parts else None
    else:
        raw_base = resolve_tsconfig_paths_alias(norm_imp, spec, aliases)
        if raw_base is None and (spec.startswith("@/") or spec.startswith("~/")):
            sub = spec[2:]
            m_pkg = re.match(r"^((?:apps|packages|web|libs)/[^/]+/)", norm_imp)
            if m_pkg:
                cand_pkg = f"{m_pkg.group(1)}src/{sub}"
                hit = _probe_module_with_fn(cand_pkg, probe_fn)
                if hit is not None:
                    return hit
            raw_base = f"src/{sub}"
    if not raw_base:
        return None
    return _probe_module_with_fn(raw_base, probe_fn)


def resolve_local_import(
    reader: RepoReader,
    ref: Optional[str],
    importer: str,
    spec: str,
    aliases: Sequence[Tuple[str, str, str]],
) -> Optional[str]:
    return resolve_local_module(
        importer,
        spec,
        lambda cand: reader.read(ref, cand) is not None,
        aliases=aliases,
    )


def _update_brace_depth_ignoring_strings(line: str, depth: int) -> int:
    """Update brace depth across a comment-stripped line while skipping string/template literals."""
    i = 0
    n = len(line)
    in_quote: Optional[str] = None
    while i < n:
        ch = line[i]
        if in_quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        i += 1
    return depth


def scan_transitive_side_effects_with_reader(
    start_rel: str,
    read_fn: Callable[[str], Optional[str]],
    aliases: Optional[Sequence[Tuple[str, str, str]]] = None,
    max_depth: int = 4,
) -> List[Dict[str, object]]:
    """BFS-scan a module and its local static import graph for top-level side effects."""
    visited: Set[str] = set()
    queue: List[Tuple[str, int]] = [(start_rel, 0)]
    hits: List[Dict[str, object]] = []
    while queue:
        cur, depth = queue.pop(0)
        if cur in visited or depth > max_depth:
            continue
        visited.add(cur)
        raw = read_fn(cur)
        if not raw:
            continue
        content = extract_sfc_scripts(raw) if Path(cur).suffix.lower() in (".vue", ".svelte") else raw
        cleaned = strip_comments_only(content)
        orig_lines = content.splitlines()
        brace_depth = 0
        for idx, clean_line in enumerate(cleaned.splitlines(), 1):
            line_depth = brace_depth
            brace_depth = _update_brace_depth_ignoring_strings(clean_line, brace_depth)
            if not clean_line.strip():
                continue
            m = TOP_LEVEL_SIDE_EFFECT_RE.search(clean_line)
            if m is None and line_depth == 0:
                m = TOP_LEVEL_ONLY_SIDE_EFFECT_RE.search(clean_line)
            if m:
                raw_disp = orig_lines[idx - 1].strip() if idx - 1 < len(orig_lines) else clean_line.strip()
                hits.append({"file": cur, "line": idx, "code": raw_disp[:110], "pattern": m.group(0)})
        if depth < max_depth:
            for spec in extract_static_imports(content):
                if STYLE_OR_TYPE_SPEC_RE.search(spec):
                    continue
                resolved = resolve_local_module(
                    cur, spec, lambda cand: read_fn(cand) is not None, aliases=aliases
                )
                if resolved and resolved not in visited:
                    queue.append((resolved, depth + 1))
    return hits


def scan_transitive_side_effects(
    reader: RepoReader,
    base_ref: Optional[str],
    start_file: str,
    aliases: Sequence[Tuple[str, str, str]],
    max_depth: int = 4,
) -> List[Dict[str, object]]:
    return scan_transitive_side_effects_with_reader(
        start_file,
        lambda rel: reader.read(base_ref, rel),
        aliases=aliases,
        max_depth=max_depth,
    )


def collect_reachable_local_modules(
    start_files: Sequence[str],
    reader: RepoReader,
    ref: Optional[str],
    aliases: Sequence[Tuple[str, str, str]],
    max_depth: int = 4,
) -> Set[str]:
    """BFS-collect all local modules reachable from `start_files` via runtime static imports."""
    visited: Set[str] = set()
    queue: List[Tuple[str, int]] = [(_strip_dot_slash(sf), 0) for sf in start_files if sf]
    while queue:
        cur, depth = queue.pop(0)
        if cur in visited or depth > max_depth:
            continue
        visited.add(cur)
        if depth >= max_depth:
            continue
        raw = reader.read(ref, cur)
        if not raw:
            continue
        content = extract_sfc_scripts(raw) if Path(cur).suffix.lower() in (".vue", ".svelte") else raw
        for spec in extract_static_imports(content):
            if STYLE_OR_TYPE_SPEC_RE.search(spec):
                continue
            resolved = resolve_local_import(reader, ref, cur, spec, aliases)
            if resolved:
                norm_res = _strip_dot_slash(resolved)
                if norm_res not in visited:
                    queue.append((norm_res, depth + 1))
    return visited


def _collect_fn_header_ctx(stripped_lines: Sequence[str], idx: int, before_brace: str, max_lookback: int = 16) -> str:
    """Collect multi-line TS/JS function header up to `max_lookback` lines, stopping at prior closed statements."""
    kept: List[str] = [before_brace]
    for prev_i in range(idx - 1, max(-1, idx - max_lookback - 1), -1):
        pl = stripped_lines[prev_i]
        if pl.rstrip().endswith(("}", ";", "{")):
            break
        kept.append(pl)
    return "\n".join(reversed(kept))


def _is_fn_opening_brace(stripped_lines: Sequence[str], idx: int, c_idx: int) -> bool:
    before_brace = stripped_lines[idx][:c_idx + 1]
    if re.search(
        r"(?:^|[\n;{}])\s*(?:else\s+)?(?:if|for|while|switch|try|catch|finally|do)\b[^{]*\{\s*$",
        before_brace,
    ):
        return False
    if re.search(r"(?:(?<!=)=|return|\(|,|\[|\?)\s*\{\s*$", before_brace):
        return False
    header_ctx = _collect_fn_header_ctx(stripped_lines, idx, before_brace)
    if re.search(r"=>\s*\{\s*$", header_ctx):
        return True
    if re.search(r"\bfunction\b[\s\S]*\)\s*(?::[\s\S]*)?\{\s*$", header_ctx):
        return True
    return bool(
        re.search(
            r"(?:^|[\n;])\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:public\s+|private\s+|protected\s+)?(?:static\s+)?(?!if\b|for\b|while\b|switch\b|catch\b)[A-Za-z_$][\w$]*\s*(?:<[^>]*>)?\s*\([\s\S]*\)\s*(?::[\s\S]*)?\{\s*$",
            header_ctx,
        )
    )


def _is_try_opening_brace(stripped_lines: Sequence[str], idx: int, c_idx: int) -> bool:
    before_brace = stripped_lines[idx][:c_idx + 1]
    return bool(re.search(r"(?:^|[\n;{}])\s*try\s*\{\s*$", before_brace))


def _is_inside_nested_fn_in_try(stripped_lines: Sequence[str], line_idx: int, col_start: int) -> bool:
    """Return True if (line_idx, col_start) lies inside a nested function body enclosed by an outer `try {`."""
    brace_balance = 0
    saw_nested_fn = False
    for idx in range(line_idx, -1, -1):
        line = stripped_lines[idx]
        end_c = col_start if idx == line_idx else len(line)
        for c_idx in range(end_c - 1, -1, -1):
            ch = line[c_idx]
            if ch == "}":
                brace_balance += 1
            elif ch == "{":
                if brace_balance > 0:
                    brace_balance -= 1
                    continue
                if _is_try_opening_brace(stripped_lines, idx, c_idx):
                    return saw_nested_fn
                if _is_fn_opening_brace(stripped_lines, idx, c_idx):
                    saw_nested_fn = True
    return False


def analyze_script_blocks(
    script_code: str,
    added_line_nums: Set[int],
    max_depth: int = 3,
) -> Tuple[List[Dict[str, object]], Set[int], Set[int], Set[int]]:
    """Single-pass brace-aware analyzer returning deep nesting warnings and try/catch line sets."""
    stripped = strip_comments_and_strings(script_code)
    orig_lines = script_code.splitlines()
    stripped_lines = stripped.splitlines()

    brace_stack: List[str] = []
    active_try_frames: List[Tuple[int, Set[int], Set[int]]] = []
    just_closed_try_lines: Optional[Set[int]] = None
    in_try_catch_lines: Set[int] = set()
    inside_any_try_lines: Set[int] = set()
    in_catch_lines: Set[int] = set()
    deep_warnings: List[Dict[str, object]] = []
    reported_lines: Set[int] = set()

    pending_kind: Optional[str] = None
    pending_needs_paren: bool = False
    pending_saw_paren: bool = False
    pending_is_catch: bool = False
    pending_paren_base: int = 0
    paren_depth = 0
    prev_nonspace_char = ""

    def _clear_pending() -> None:
        nonlocal pending_kind, pending_needs_paren, pending_saw_paren, pending_is_catch
        pending_kind = None
        pending_needs_paren = False
        pending_saw_paren = False
        pending_is_catch = False

    token_re = re.compile(r"[A-Za-z_$][\w$]*|[(){};.]")

    for lineno, s_line in enumerate(stripped_lines, 1):
        for t_depth, same_fn_lines, any_lines in active_try_frames:
            any_lines.add(lineno)
            inside_any_try_lines.add(lineno)
            if "fn" not in brace_stack[t_depth:]:
                same_fn_lines.add(lineno)
        if "catch" in brace_stack:
            in_catch_lines.add(lineno)

        for m in token_re.finditer(s_line):
            tok = m.group(0)

            if just_closed_try_lines is not None:
                if tok == "catch" and prev_nonspace_char != ".":
                    in_try_catch_lines.update(just_closed_try_lines)
                just_closed_try_lines = None

            if tok == "(":
                if pending_is_catch and paren_depth == pending_paren_base:
                    pending_needs_paren = True
                    pending_saw_paren = False
                    pending_is_catch = False
                paren_depth += 1
                prev_nonspace_char = "("
            elif tok == ")":
                paren_depth = max(0, paren_depth - 1)
                if pending_kind is not None and pending_needs_paren and paren_depth == pending_paren_base:
                    pending_saw_paren = True
                prev_nonspace_char = ")"
            elif tok == ";":
                if pending_kind is not None and paren_depth <= pending_paren_base:
                    _clear_pending()
                prev_nonspace_char = ";"
            elif tok == ".":
                prev_nonspace_char = "."
            elif tok == "{":
                can_open_ctrl = (
                    pending_kind is not None
                    and paren_depth <= pending_paren_base
                    and (not pending_needs_paren or pending_saw_paren)
                )
                if can_open_ctrl:
                    kind = str(pending_kind)
                    _clear_pending()
                    brace_stack.append(kind)
                    if kind == "try":
                        active_try_frames.append((len(brace_stack), {lineno}, {lineno}))
                        inside_any_try_lines.add(lineno)
                    elif kind == "catch":
                        in_catch_lines.add(lineno)
                    ctrl_depth = sum(1 for b in brace_stack if b in ("ctrl", "try", "catch"))
                    if ctrl_depth > max_depth and lineno in added_line_nums and lineno not in reported_lines:
                        reported_lines.add(lineno)
                        raw_code = orig_lines[lineno - 1].strip() if lineno - 1 < len(orig_lines) else ""
                        deep_warnings.append({
                            "line": lineno,
                            "depth": ctrl_depth,
                            "code": raw_code[:100],
                        })
                else:
                    if _is_fn_opening_brace(stripped_lines, lineno - 1, m.start()):
                        brace_stack.append("fn")
                    else:
                        brace_stack.append("other")
                prev_nonspace_char = "{"
            elif tok == "}":
                if brace_stack:
                    popped_depth = len(brace_stack)
                    popped = brace_stack.pop()
                    if popped == "try" and active_try_frames and active_try_frames[-1][0] == popped_depth:
                        _, closed_same_fn_lines, _ = active_try_frames.pop()
                        just_closed_try_lines = closed_same_fn_lines
                if pending_kind is not None and paren_depth <= pending_paren_base:
                    _clear_pending()
                prev_nonspace_char = "}"
            else:
                if tok in CTRL_KEYWORDS and prev_nonspace_char != ".":
                    if tok == "try":
                        pending_kind = "try"
                        pending_needs_paren = False
                        pending_saw_paren = True
                        pending_is_catch = False
                        pending_paren_base = paren_depth
                    elif tok in CTRL_PAREN_KEYWORDS:
                        pending_kind = "ctrl"
                        pending_needs_paren = True
                        pending_saw_paren = False
                        pending_is_catch = False
                        pending_paren_base = paren_depth
                    elif tok == "catch":
                        pending_kind = "catch"
                        pending_needs_paren = False
                        pending_saw_paren = True
                        pending_is_catch = True
                        pending_paren_base = paren_depth
                    else:
                        pending_kind = "ctrl"
                        pending_needs_paren = False
                        pending_saw_paren = True
                        pending_is_catch = False
                        pending_paren_base = paren_depth
                elif pending_kind is not None and paren_depth <= pending_paren_base:
                    if pending_saw_paren:
                        _clear_pending()
                    elif tok != "await":
                        _clear_pending()
                prev_nonspace_char = "W"

    return deep_warnings, in_try_catch_lines, inside_any_try_lines, in_catch_lines


def analyze_script_structure(
    script_code: str,
    added_line_nums: Set[int],
    max_depth: int = 3,
) -> Tuple[List[Dict[str, object]], Set[int]]:
    """Backward-compatible wrapper returning (deep_warnings, in_try_catch_lines)."""
    deep_warnings, in_try_catch_lines, _, _ = analyze_script_blocks(script_code, added_line_nums, max_depth=max_depth)
    return deep_warnings, in_try_catch_lines


def check_long_added_functions(script_code: str, added_line_nums: Set[int], limit: int = 50) -> List[Dict[str, object]]:
    """Soft hint (unified across --mid and post modes) for newly added functions exceeding `limit` lines."""
    stripped = strip_comments_and_strings(script_code)
    lines = stripped.splitlines()
    orig_lines = script_code.splitlines()
    fn_re = re.compile(
        r"\b(?:async\s+)?function\s+([A-Za-z_$][\w$]*)?|\bconst\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?\([^)]*\)\s*(?::[^=]+)?=>"
    )
    hints: List[Dict[str, object]] = []

    i = 0
    n = len(lines)
    while i < n:
        ln = i + 1
        m = fn_re.search(lines[i])
        if m and ln in added_line_nums:
            open_idx = i
            while open_idx < min(n, i + 3) and "{" not in lines[open_idx]:
                open_idx += 1
            if open_idx < min(n, i + 3) and "{" in lines[open_idx]:
                depth = 0
                start = i
                j = open_idx
                while j < n:
                    depth += lines[j].count("{") - lines[j].count("}")
                    if depth <= 0 and j >= open_idx:
                        break
                    j += 1
                length = j - start + 1
                added_in_fn = sum(1 for k in range(start + 1, min(n, j + 1) + 1) if k in added_line_nums)
                if length > limit and added_in_fn > limit:
                    name = m.group(1) or m.group(2) or "<anonymous>"
                    hints.append({
                        "line": ln,
                        "length": length,
                        "code": orig_lines[i].strip()[:100],
                        "name": name,
                    })
                i = j + 1
                continue
        i += 1
    return hints


def _find_enclosing_call(
    stripped_lines: Sequence[str],
    line_idx: int,
    col_start: int,
    call_re: re.Pattern,
    lookback: int = 8,
) -> Optional[Tuple[int, int]]:
    """If position (line_idx, col_start) lies inside open parens of `call_re`, return (match_line_idx, match_col)."""
    win_start = max(0, line_idx - lookback)
    prefix_lines = list(stripped_lines[win_start:line_idx])
    prefix_lines.append(stripped_lines[line_idx][:col_start])
    window = "\n".join(prefix_lines)

    matches = list(call_re.finditer(window))
    for m in reversed(matches):
        open_pos = window.find("(", m.start())
        if open_pos == -1 or open_pos >= len(window):
            continue
        seg = window[open_pos:]
        balance = 0
        closed_early = False
        for ch in seg:
            if ch == "(":
                balance += 1
            elif ch == ")":
                balance -= 1
                if balance <= 0:
                    closed_early = True
                    break
        if not closed_early and balance > 0:
            m_line_offset = window.count("\n", 0, m.start())
            last_nl = window.rfind("\n", 0, m.start())
            m_col = m.start() if last_nl == -1 else (m.start() - last_nl - 1)
            return win_start + m_line_offset, m_col
    return None


def _find_enclosing_function_header(
    stripped_lines: Sequence[str],
    line_idx: int,
    col_start: int,
) -> Optional[str]:
    """Walk backward from (line_idx, col_start) to find the nearest enclosing function/method header."""
    brace_balance = 0
    for idx in range(line_idx, -1, -1):
        line = stripped_lines[idx]
        end_c = col_start if idx == line_idx else len(line)
        for c_idx in range(end_c - 1, -1, -1):
            ch = line[c_idx]
            if ch == "}":
                brace_balance += 1
            elif ch == "{":
                if brace_balance > 0:
                    brace_balance -= 1
                    continue
                before_brace = line[:c_idx + 1]
                header_ctx = _collect_fn_header_ctx(stripped_lines, idx, before_brace)
                if re.search(
                    r"(?:^|[\n;{}])\s*(?:else\s+)?(?:if|for|while|switch|try|catch|finally|do)\b[^{]*\{\s*$",
                    before_brace,
                ):
                    continue
                is_fn_body = bool(
                    re.search(r"=>\s*\{\s*$", header_ctx)
                    or re.search(r"\bfunction\b[\s\S]*\)\s*(?::[\s\S]*)?\{\s*$", header_ctx)
                    or re.search(
                        r"(?:^|[\n;])\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:public\s+|private\s+|protected\s+)?(?!if\b|for\b|while\b|switch\b|catch\b)[A-Za-z_$][\w$]*\s*(?:<[^>]*>)?\s*\([\s\S]*\)\s*(?::[\s\S]*)?\{\s*$",
                        header_ctx,
                    )
                )
                if is_fn_body:
                    return header_ctx
    return None


def _find_enclosing_function_span(
    stripped_lines: Sequence[str],
    line_idx: int,
    col_start: int,
) -> Optional[Tuple[int, int, int, int]]:
    """Return (open_ln, open_col, close_ln, close_col) of the nearest enclosing function/effect body."""
    brace_balance = 0
    open_pos: Optional[Tuple[int, int]] = None
    for idx in range(line_idx, -1, -1):
        line = stripped_lines[idx]
        end_c = col_start if idx == line_idx else len(line)
        for c_idx in range(end_c - 1, -1, -1):
            ch = line[c_idx]
            if ch == "}":
                brace_balance += 1
            elif ch == "{":
                if brace_balance > 0:
                    brace_balance -= 1
                    continue
                if _is_fn_opening_brace(stripped_lines, idx, c_idx):
                    open_pos = (idx, c_idx)
                    break
        if open_pos is not None:
            break
    if open_pos is None:
        return None

    o_ln, o_col = open_pos
    depth = 0
    for idx in range(o_ln, len(stripped_lines)):
        line = stripped_lines[idx]
        start_c = o_col if idx == o_ln else 0
        for c_idx in range(start_c, len(line)):
            ch = line[c_idx]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return (o_ln, o_col, idx, c_idx)
    return (o_ln, o_col, len(stripped_lines) - 1, len(stripped_lines[-1]) if stripped_lines else 0)


def _extract_span_text(stripped_lines: Sequence[str], span: Tuple[int, int, int, int]) -> str:
    o_ln, o_col, c_ln, c_col = span
    if o_ln == c_ln:
        return stripped_lines[o_ln][o_col:c_col + 1]
    parts = [stripped_lines[o_ln][o_col:]]
    for idx in range(o_ln + 1, c_ln):
        parts.append(stripped_lines[idx])
    parts.append(stripped_lines[c_ln][:c_col + 1])
    return "\n".join(parts)


def _extract_stmt_from(stripped_lines: Sequence[str], line_idx: int, col_start: int) -> str:
    """Extract statement/expression chain starting at (line_idx, col_start) up to its statement boundary."""
    if line_idx < 0 or line_idx >= len(stripped_lines):
        return ""
    head_line = stripped_lines[line_idx][col_start:]
    tail_lines = list(stripped_lines[line_idx + 1:min(len(stripped_lines), line_idx + 24)])
    chunk = "\n".join([head_line] + tail_lines)
    paren = 0
    brace = 0
    bracket = 0
    end_pos = len(chunk)
    line_start_pos = 0
    for i, ch in enumerate(chunk):
        if ch == "(":
            paren += 1
        elif ch == ")":
            if paren == 0 and brace == 0 and bracket == 0:
                end_pos = i
                break
            paren = max(0, paren - 1)
        elif ch == "{":
            brace += 1
        elif ch == "}":
            if brace == 0 and paren == 0 and bracket == 0:
                end_pos = i
                break
            brace = max(0, brace - 1)
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            if bracket == 0 and paren == 0 and brace == 0:
                end_pos = i
                break
            bracket = max(0, bracket - 1)
        elif ch == ";" and paren == 0 and brace == 0 and bracket == 0:
            end_pos = i
            break
        elif ch == "\n":
            if paren == 0 and brace == 0 and bracket == 0:
                cur_seg = chunk[line_start_pos:i].rstrip()
                cur_continues = cur_seg.endswith((".", "?", ":", ",", "&&", "||", "??", "=>"))
                if not cur_continues:
                    rest_stripped = chunk[i + 1:].lstrip()
                    if not rest_stripped or rest_stripped[0] not in (".", ")", "?", ":", "]"):
                        end_pos = i
                        break
            line_start_pos = i + 1
    return chunk[:end_pos]


def has_outer_promise_method(stmt: str, method_re: re.Pattern) -> bool:
    """Return True iff `method_re` (e.g. `.catch(`) is chained directly at depth 0 on the outermost expression.

    Inner callback chains such as `import('./a').then(m => m.track().catch(() => {}))` have
    `paren > 0` / `brace > 0` at the inner `.catch(` and therefore return False.
    Also stops at depth-0 expression separators (`,`, `;`, `:`, `&&`, `||`, `??`, non-optional `?`, `=`).
    """
    paren = 0
    brace = 0
    bracket = 0
    i = 0
    n = len(stmt)
    while i < n:
        ch = stmt[i]
        nxt = stmt[i + 1] if i + 1 < n else ""
        if ch == "(":
            paren += 1
        elif ch == ")":
            if paren == 0 and brace == 0 and bracket == 0:
                return False
            paren = max(0, paren - 1)
        elif ch == "{":
            brace += 1
        elif ch == "}":
            if brace == 0 and paren == 0 and bracket == 0:
                return False
            brace = max(0, brace - 1)
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            if bracket == 0 and paren == 0 and brace == 0:
                return False
            bracket = max(0, bracket - 1)
        elif paren == 0 and brace == 0 and bracket == 0:
            if ch == ".":
                if method_re.match(stmt[i:]):
                    return True
            elif ch in (",", ";", ":"):
                return False
            elif ch == "?" and nxt != ".":
                return False
            elif (ch == "&" and nxt == "&") or (ch == "|" and nxt == "|"):
                return False
            elif ch == "=" and nxt != ">":
                return False
        i += 1
    return False


def has_outer_promise_catch(stmt: str) -> bool:
    """Return True iff `.catch(` is chained at depth 0 on the outermost Promise expression."""
    return has_outer_promise_method(stmt, OUTER_CATCH_AT_DOT_RE)


def has_outer_promise_then(stmt: str) -> bool:
    """Return True iff `.then(` is chained at depth 0 on the outermost Promise expression."""
    return has_outer_promise_method(stmt, OUTER_THEN_AT_DOT_RE)


def _extract_fn_param_names(header_text: str) -> Set[str]:
    """Extract top-level parameter identifier names from a JS/TS function or arrow header."""
    trimmed = re.sub(r"\{\s*$", "", header_text.strip())
    trimmed = re.sub(r"=>\s*$", "", trimmed).strip()
    anchor_pos = 0
    m_fn = re.search(r"\bfunction\b(?:\s+[A-Za-z_$][\w$]*)?", trimmed)
    if m_fn:
        anchor_pos = m_fn.end()
    else:
        eq_pos = trimmed.find("=")
        if eq_pos != -1:
            anchor_pos = eq_pos + 1
    sub = trimmed[anchor_pos:].lstrip()
    if sub.startswith("<"):
        angle = 0
        idx = 0
        while idx < len(sub):
            ch = sub[idx]
            if ch == "<":
                angle += 1
            elif ch == ">":
                if idx > 0 and sub[idx - 1] == "=":
                    idx += 1
                    continue
                angle -= 1
                if angle == 0:
                    sub = sub[idx + 1:].lstrip()
                    break
            idx += 1
    if sub.startswith("async"):
        sub = sub[5:].lstrip()
    if sub.startswith("("):
        depth = 0
        end_p = -1
        for i, ch in enumerate(sub):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end_p = i
                    break
        if end_p <= 1:
            return set()
        inner = sub[1:end_p]
        params: List[str] = []
        buf: List[str] = []
        p_d = b_d = s_d = a_d = 0
        for i, ch in enumerate(inner):
            if ch == "(":
                p_d += 1
            elif ch == ")":
                p_d = max(0, p_d - 1)
            elif ch == "{":
                b_d += 1
            elif ch == "}":
                b_d = max(0, b_d - 1)
            elif ch == "[":
                s_d += 1
            elif ch == "]":
                s_d = max(0, s_d - 1)
            elif ch == "<":
                a_d += 1
            elif ch == ">" and not (i > 0 and inner[i - 1] == "="):
                a_d = max(0, a_d - 1)
            elif ch == "," and p_d == 0 and b_d == 0 and s_d == 0 and a_d == 0:
                params.append("".join(buf).strip())
                buf = []
                continue
            buf.append(ch)
        if buf:
            params.append("".join(buf).strip())
        names: Set[str] = set()
        for p in params:
            p_clean = re.sub(r"^\.\.\.", "", p).strip()
            m_name = re.match(r"^([A-Za-z_$][\w$]*)", p_clean)
            if m_name:
                names.add(m_name.group(1))
        return names
    m_single = re.match(r"^([A-Za-z_$][\w$]*)\s*$", sub)
    if m_single:
        return {m_single.group(1)}
    return set()


def normalize_asset_stem(raw_stem: str) -> str:
    norm = raw_stem.replace("\\", "/")
    norm = re.sub(r"^(?:@/|~/|(?:apps|packages|libs|web)/[^/]+/|src/|public/|\.\.?/|/)+", "", norm)
    return norm


def extract_replaced_asset_pairs(removed_text: str, added_text: str) -> Set[Tuple[str, str]]:
    """Shared extractor for legacy (.png/.gif/.jpg) -> modern (.webp/.avif) replacements."""
    rem_assets = set(LEGACY_ASSET_REF_RE.findall(removed_text))
    add_modern = set(MODERN_ASSET_REF_RE.findall(added_text))
    if not rem_assets or not add_modern:
        return set()
    modern_basenames: Set[str] = set()
    for a in add_modern:
        norm_a = normalize_asset_stem(a)
        if norm_a:
            modern_basenames.add(norm_a.rsplit("/", 1)[-1].lower())
    if not modern_basenames:
        return set()
    matched: Set[Tuple[str, str]] = set()
    for stem, old_ext in rem_assets:
        norm_stem = normalize_asset_stem(stem)
        if not norm_stem:
            continue
        old_base = norm_stem.rsplit("/", 1)[-1].lower()
        if old_base and old_base in modern_basenames:
            matched.add((norm_stem, old_ext.lower()))
    return matched


def picture_line_ranges(content: str) -> List[Tuple[int, int]]:
    """Return 1-based inclusive (start_line, end_line) spans of every <picture>...</picture> block."""
    ranges: List[Tuple[int, int]] = []
    for m in re.finditer(r"<picture\b[^>]*>[\s\S]*?</picture>", content, re.IGNORECASE):
        start_ln = content.count("\n", 0, m.start()) + 1
        end_ln = content.count("\n", 0, m.end()) + 1
        ranges.append((start_ln, end_ln))
    return ranges


def line_in_ranges(lineno: int, ranges: Sequence[Tuple[int, int]]) -> bool:
    for lo, hi in ranges:
        if lo <= lineno <= hi:
            return True
    return False


_TEST_CALL_START_RE = re.compile(
    r"(?<![.\w$])(it|test)(?:\.(?:only|skip|concurrent|todo|fails|each))*\s*\("
)
_TEST_EACH_START_RE = re.compile(r"(?<![.\w$])(it|test)(?:\.(?:only|skip|concurrent))?\.each\b")


def _iter_test_blocks(masked_lines: Sequence[str]) -> List[Tuple[int, int, str]]:
    """Full-file paren/brace scanner locating arbitrary-length `it`/`test`/`.each` callback bodies.

    Input `masked_lines` MUST come from `strip_comments_and_strings(src).splitlines()` so strings,
    regexes, and comments never corrupt paren/brace depth. Excludes `beforeEach`/`afterEach`/`describe`.
    Returns 1-based inclusive `(start_ln, end_ln, kind)` spans for each test callback body.
    """
    text = "\n".join(masked_lines)
    if not text:
        return []
    line_starts: List[int] = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            line_starts.append(i + 1)

    def _pos_to_line(pos: int) -> int:
        lo, hi = 0, len(line_starts) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if line_starts[mid] <= pos:
                lo = mid + 1
            else:
                hi = mid - 1
        return hi + 1

    n = len(text)
    blocks: List[Tuple[int, int, str]] = []
    seen_spans: Set[Tuple[int, int]] = set()

    for m in _TEST_CALL_START_RE.finditer(text):
        full_match = m.group(0)
        kind = m.group(1)
        if ".todo" in full_match:
            continue
        open_paren = text.find("(", m.start())
        if open_paren == -1:
            continue

        is_each = bool(_TEST_EACH_START_RE.match(text[m.start():m.end()]))
        cur_paren = open_paren
        if is_each:
            # Skip first `.each(...)` table argument list, then locate the second `(...)` call
            p_depth = 0
            idx = cur_paren
            while idx < n:
                c = text[idx]
                if c == "(":
                    p_depth += 1
                elif c == ")":
                    p_depth -= 1
                    if p_depth == 0:
                        idx += 1
                        break
                idx += 1
            while idx < n and text[idx] in " \t\r\n":
                idx += 1
            if idx >= n or text[idx] != "(":
                continue
            cur_paren = idx

        # Scan inside the test(...) call arguments to find its callback body `{ ... }`
        p_depth = 0
        b_depth = 0
        idx = cur_paren
        body_open: Optional[int] = None
        body_close: Optional[int] = None
        while idx < n:
            c = text[idx]
            if c == "(":
                p_depth += 1
            elif c == ")":
                p_depth -= 1
                if p_depth == 0:
                    break
            elif c == "{":
                if b_depth == 0 and p_depth == 1:
                    # Verify this `{` opens a callback function body (preceded by `=>` or `function`)
                    lookback = text[max(cur_paren, idx - 120):idx]
                    if "=>" in lookback or re.search(r"\bfunction\b", lookback):
                        body_open = idx
                b_depth += 1
            elif c == "}":
                if b_depth > 0:
                    b_depth -= 1
                    if b_depth == 0 and body_open is not None:
                        body_close = idx
                        break
            idx += 1

        if body_open is not None and body_close is not None:
            start_ln = _pos_to_line(body_open)
            end_ln = _pos_to_line(body_close)
            span = (start_ln, end_ln)
            if span not in seen_spans:
                seen_spans.add(span)
                blocks.append((start_ln, end_ln, f"{kind}.each" if is_each else kind))

    blocks.sort(key=lambda item: (item[0], item[1]))
    return blocks
