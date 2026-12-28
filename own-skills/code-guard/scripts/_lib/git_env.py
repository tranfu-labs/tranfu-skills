"""Git topology, diff collection, cached RepoReader, Node env & Monorepo workspace helpers (Python 3.9+ stdlib only)."""
from __future__ import annotations

import difflib
import fnmatch
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from _lib.config import _read_json_safe

EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

CODE_EXTS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"}
STYLE_EXTS = {".css", ".less", ".scss", ".sass", ".html"}
TEXT_SCAN_EXTS = CODE_EXTS | STYLE_EXTS | {".json", ".toml", ".yaml", ".yml"}

BINARY_EXTS = {
    ".svg", ".webp", ".avif", ".png", ".gif", ".jpg", ".jpeg", ".ico",
    ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".mp3", ".pdf", ".zip", ".gz",
}

DIFF_EXCLUDE_PATHSPECS = [
    ":!*.svg",
    ":!*.webp",
    ":!*.avif",
    ":!*.png",
    ":!*.gif",
    ":!*.jpg",
    ":!*.jpeg",
    ":!*.ico",
    ":!*.woff",
    ":!*.woff2",
    ":!*.ttf",
    ":!*.eot",
    ":!*.mp4",
    ":!*.mp3",
    ":!*.pdf",
    ":!*.lock",
    ":!package-lock.json",
    ":!pnpm-lock.yaml",
    ":!yarn.lock",
    ":!bun.lockb",
    ":!bun.lock",
    ":!.code-guard",
    ":!.code-guard/**",
    ":!.pr-gate",
    ":!.pr-gate/**",
]

LOCKFILE_BASENAMES = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lockb",
    "bun.lock",
}

CONVENTIONAL_BASES = ("origin/main", "origin/master", "main", "master")

INTERNAL_CONFIG_RE = re.compile(r"(?:^|/)(?:\.code-guard|\.pr-gate)/config\.json$")
_IMPORT_OR_REEXPORT_ONLY_LINE_RE = re.compile(
    r"^\s*(?:"
    r"import\s+(?:type\s+)?(?:[\s\S]*?\bfrom\s+)?['\"][^'\"]+['\"]\s*;?"
    r"|export\s+(?:type\s+)?(?:\*(?:\s+as\s+[A-Za-z_$][\w$]*)?|\{[^;{}]*\})\s*from\s+['\"][^'\"]+['\"]\s*;?"
    r"|import\s*\(\s*['\"][^'\"]+['\"]\s*\)\s*;?"
    r"|require\s*\(\s*['\"][^'\"]+['\"]\s*\)\s*;?"
    r"|//.*|/\*.*|\*.*"
    r")\s*$"
)
_SENSITIVE_OR_ENTRY_MOVE_RE = re.compile(
    r"(?:^|/)(?:router|routes|auth(?!or(?!iz))|payment|checkout|billing|wallet|login|oauth|app/api|pages/api|server|middleware|guard)(?:/|\.[cm]?[jt]sx?$)"
    r"|^(?:(?:apps|packages|libs|web)/[^/]+/)?(?:src/)?(?:index\.html|(?:index|main|entry|App|app)\.(?:[cm]?[jt]sx?|vue|svelte))$",
    re.IGNORECASE,
)


def _strip_dot_slash(rel_path: str) -> str:
    norm = rel_path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def is_internal_config_path(rel_path: str) -> bool:
    """Return True iff `rel_path` targets a `.code-guard/config.json` or `.pr-gate/config.json` policy file."""
    return bool(INTERNAL_CONFIG_RE.search(_strip_dot_slash(rel_path)))


def is_internal_gate_path(rel_path: str) -> bool:
    norm = _strip_dot_slash(rel_path)
    for d in (".code-guard", ".pr-gate"):
        if norm == d or norm.startswith(d + "/") or f"/{d}/" in norm:
            return True
    return False


def is_lockfile_path(rel_path: str) -> bool:
    name = Path(_strip_dot_slash(rel_path)).name.lower()
    return name in LOCKFILE_BASENAMES or name.endswith(".lock")


def is_test_file(rel_path: str) -> bool:
    norm = _strip_dot_slash(rel_path).lower()
    if ".test." in norm or ".spec." in norm:
        return True
    parts = norm.split("/")
    return "__tests__" in parts or "__mocks__" in parts


def _porcelain_line_path(line: str) -> str:
    raw = line[3:].strip() if len(line) > 3 else ""
    if " -> " in raw:
        raw = raw.split(" -> ", 1)[1].strip()
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        raw = raw[1:-1]
    return _strip_dot_slash(raw)


def _is_ignored_diff_file(rel_path: str, *, allow_internal_config: bool = False) -> bool:
    if is_internal_gate_path(rel_path):
        if allow_internal_config and is_internal_config_path(rel_path):
            return False
        return True
    p = Path(rel_path)
    if "node_modules" in p.parts:
        return True
    if p.name in LOCKFILE_BASENAMES:
        return True
    if p.suffix.lower() in BINARY_EXTS or p.name.endswith(".lock"):
        return True
    return False


def git_run(repo: Path, *args: str) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            errors="replace",
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except OSError as exc:
        return 127, "", str(exc)


def is_git_repo(repo: Path) -> bool:
    rc, out, _ = git_run(repo, "rev-parse", "--is-inside-work-tree")
    return rc == 0 and out.strip() == "true"


def git_ref_sha(repo: Path, ref: str) -> Optional[str]:
    if not ref:
        return None
    rc, out, _ = git_run(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if rc == 0 and out.strip():
        return out.strip()
    return None


def git_current_branch(repo: Path) -> str:
    rc, out, _ = git_run(repo, "symbolic-ref", "--short", "HEAD")
    if rc == 0 and out.strip():
        return out.strip()
    sha = git_ref_sha(repo, "HEAD")
    return f"detached:{sha[:12]}" if sha else "detached"


def is_strict_clean_worktree(repo: Path) -> bool:
    """Return True iff `git status --porcelain` is completely empty (no staged, unstaged, or untracked files)."""
    rc, out, _ = git_run(repo, "status", "--porcelain")
    return rc == 0 and not out.strip()


def _has_origin_remote_refs(repo: Path) -> bool:
    rc, out, _ = git_run(repo, "for-each-ref", "--count=1", "refs/remotes/origin/")
    return rc == 0 and bool(out.strip())


def _is_worktree_dirty(repo: Path) -> bool:
    rc_st, st_out, _ = git_run(repo, "status", "--porcelain", "-uall")
    if rc_st != 0:
        return False
    for line in st_out.splitlines():
        if not line.strip():
            continue
        p = _porcelain_line_path(line)
        if is_lockfile_path(p):
            continue
        if is_internal_gate_path(p) and not is_internal_config_path(p):
            continue
        return True
    return False


def resolve_base_ref(
    repo: Path,
    requested_base: Optional[str] = "auto",
    *,
    is_dirty: Optional[bool] = None,
    strict_refs: bool = False,
) -> Tuple[Optional[str], Dict[str, object]]:
    """Resolve base git ref safely without crashing on origin/master or cold-start repos.

    When `strict_refs=True`, an unresolvable explicit base ref fails fast with `ref_error`
    (`AUDIT_SHA_UNRESOLVED`) rather than silently falling back to a local branch.
    """
    info: Dict[str, object] = {
        "requested_base": requested_base or "auto",
        "base_fallback": False,
        "cold_start": False,
        "ref_error": None,
    }
    req = (requested_base or "").strip()
    if req and req.lower() != "auto":
        sha = git_ref_sha(repo, req)
        if sha:
            info["base_sha"] = sha
            return req, info
        if strict_refs:
            info["ref_error"] = f"AUDIT_SHA_UNRESOLVED: base ref '{req}' cannot be resolved locally."
            return None, info
        info["base_fallback"] = True

    head_sha = git_ref_sha(repo, "HEAD")
    if not head_sha:
        if strict_refs:
            info["ref_error"] = "AUDIT_SHA_UNRESOLVED: repository has no resolvable HEAD commit."
            return None, info
        info["cold_start"] = True
        return None, info

    for candidate in CONVENTIONAL_BASES:
        sha = git_ref_sha(repo, candidate)
        if not sha:
            continue
        if candidate in ("main", "master") and sha == head_sha and not _has_origin_remote_refs(repo):
            dirty_flag = _is_worktree_dirty(repo) if is_dirty is None else bool(is_dirty)
            if not dirty_flag:
                rc_br, br_out, _ = git_run(repo, "symbolic-ref", "--short", "HEAD")
                cur_branch = br_out.strip() if rc_br == 0 else ""
                if cur_branch in (candidate, ""):
                    parent_sha = git_ref_sha(repo, "HEAD~1")
                    if parent_sha:
                        info["base_sha"] = parent_sha
                        info["local_head_fallback"] = True
                        return "HEAD~1", info
        info["base_sha"] = sha
        return candidate, info

    parent_sha = git_ref_sha(repo, "HEAD~1")
    if parent_sha:
        info["base_sha"] = parent_sha
        return "HEAD~1", info

    info["base_sha"] = EMPTY_TREE_SHA
    info["cold_start"] = True
    return EMPTY_TREE_SHA, info


def _synthesize_new_file_diff(repo: Path, rel_path: str, *, allow_internal_config: bool = False) -> str:
    if _is_ignored_diff_file(rel_path, allow_internal_config=allow_internal_config):
        return ""
    abs_path = repo / rel_path
    if not abs_path.is_file():
        return ""
    try:
        raw = abs_path.read_bytes()
        if b"\x00" in raw[:4096]:
            return ""
        text = raw.decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = text.splitlines()
    count = len(lines)
    header = [
        f"diff --git a/{rel_path} b/{rel_path}",
        "new file mode 100644",
        "--- /dev/null",
        f"+++ b/{rel_path}",
        f"@@ -0,0 +1,{max(1, count)} @@",
    ]
    body = [f"+{line}" for line in lines]
    return "\n".join(header + body) + "\n"


def _collect_targeted_config_diffs(
    repo: Path,
    config_files: Sequence[str],
    compare_ref: Optional[str],
    rev_range: Optional[str],
    use_wt: bool,
    untracked_configs: Set[str],
) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for cfg_rel in sorted(set(config_files)):
        if use_wt and cfg_rel in untracked_configs:
            syn = _synthesize_new_file_diff(repo, cfg_rel, allow_internal_config=True)
            if syn:
                out[cfg_rel] = syn
            continue
        if compare_ref is None and not rev_range:
            syn = _synthesize_new_file_diff(repo, cfg_rel, allow_internal_config=True)
            if syn:
                out[cfg_rel] = syn
            continue
        diff_args = (
            ("diff", "-U3", compare_ref, "--", cfg_rel)
            if use_wt and compare_ref
            else ("diff", "-U3", rev_range or "", "--", cfg_rel)
        )
        rc, d_out, _ = git_run(repo, *diff_args)
        if rc == 0 and d_out.strip():
            out[cfg_rel] = d_out
        elif use_wt:
            syn = _synthesize_new_file_diff(repo, cfg_rel, allow_internal_config=True)
            if syn:
                out[cfg_rel] = syn
    return out


def _compute_rename_only_stats(
    repo: Path,
    changed_files: Sequence[str],
    diff_text: str,
    *,
    compare_ref: Optional[str],
    rev_range: Optional[str],
    use_wt: bool,
    untracked_files: Sequence[str],
) -> Dict[str, object]:
    """Detect pure directory-move / rename / import-path-only refactors via `git diff -M95%` + unstaged pairing."""
    default_stats: Dict[str, object] = {
        "is_rename_only": False,
        "renamed_pairs": [],
        "renamed_new_paths": [],
        "non_import_logic_loc": 0,
        "touched_sensitive_or_entry": False,
    }
    non_test_code = [
        f for f in changed_files
        if Path(f).suffix.lower() in CODE_EXTS and not is_test_file(f) and not is_internal_gate_path(f)
    ]
    if not non_test_code:
        return default_stats

    renamed_pairs: List[Tuple[str, str]] = []
    deleted_files: List[str] = []
    added_files: List[str] = []
    modified_files: List[str] = []

    ns_args: Optional[Tuple[str, ...]] = None
    if use_wt and compare_ref:
        ns_args = ("diff", "-M95%", "--name-status", compare_ref)
    elif not use_wt and rev_range:
        ns_args = ("diff", "-M95%", "--name-status", rev_range)

    if ns_args:
        rc_ns, ns_out, _ = git_run(repo, *ns_args)
        if rc_ns == 0:
            for raw in ns_out.splitlines():
                parts = raw.split("\t")
                if not parts:
                    continue
                code = parts[0]
                if code.startswith("R") and len(parts) >= 3:
                    old_p, new_p = _strip_dot_slash(parts[1]), _strip_dot_slash(parts[2])
                    if not is_internal_gate_path(new_p) and not is_lockfile_path(new_p):
                        renamed_pairs.append((old_p, new_p))
                elif code == "D" and len(parts) >= 2:
                    p = _strip_dot_slash(parts[1])
                    if Path(p).suffix.lower() in CODE_EXTS and not is_test_file(p) and not is_internal_gate_path(p):
                        deleted_files.append(p)
                elif code == "A" and len(parts) >= 2:
                    p = _strip_dot_slash(parts[1])
                    if Path(p).suffix.lower() in CODE_EXTS and not is_test_file(p) and not is_internal_gate_path(p):
                        added_files.append(p)
                elif code == "M" and len(parts) >= 2:
                    p = _strip_dot_slash(parts[1])
                    if Path(p).suffix.lower() in CODE_EXTS and not is_test_file(p) and not is_internal_gate_path(p):
                        modified_files.append(p)

    # Mode A unstaged worktree pairing: match deleted tracked files with untracked new files (>=95% similarity)
    untracked_code = [
        _strip_dot_slash(u) for u in untracked_files
        if Path(u).suffix.lower() in CODE_EXTS and not is_test_file(u) and not is_internal_gate_path(u)
    ]
    unmatched_untracked = list(untracked_code)
    if use_wt and compare_ref and deleted_files and unmatched_untracked:
        untracked_text: Dict[str, str] = {}
        for u in unmatched_untracked:
            try:
                untracked_text[u] = (repo / u).read_text(encoding="utf-8", errors="replace")
            except OSError:
                untracked_text[u] = ""
        paired_del: Set[str] = set()
        paired_unt: Set[str] = set()
        for d_rel in deleted_files:
            old_txt = _read_ref_text(repo, d_rel, compare_ref) or ""
            if not old_txt:
                continue
            best_u: Optional[str] = None
            best_ratio = 0.0
            for u_rel in unmatched_untracked:
                if u_rel in paired_unt:
                    continue
                new_txt = untracked_text.get(u_rel, "")
                if not new_txt:
                    continue
                if old_txt == new_txt:
                    ratio = 1.0
                else:
                    ratio = difflib.SequenceMatcher(None, old_txt, new_txt).ratio()
                if ratio >= 0.95 and ratio > best_ratio:
                    best_ratio = ratio
                    best_u = u_rel
            if best_u is not None:
                renamed_pairs.append((d_rel, best_u))
                paired_del.add(d_rel)
                paired_unt.add(best_u)
        deleted_files = [d for d in deleted_files if d not in paired_del]
        unmatched_untracked = [u for u in unmatched_untracked if u not in paired_unt]

    if not renamed_pairs:
        return default_stats

    # Reject if there are unpaired added/deleted code files beyond renamed pairs
    if deleted_files or added_files or unmatched_untracked:
        return default_stats

    renamed_new_set = {new_p for _, new_p in renamed_pairs}
    renamed_old_set = {old_p for old_p, _ in renamed_pairs}

    # Count non-import logic lines in modified files & renamed files
    non_import_logic_loc = 0
    for chunk in re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE):
        if not chunk.startswith("diff --git "):
            continue
        first_line = chunk.splitlines()[0]
        m = re.search(r" b/(.+)$", first_line)
        rel_f = _strip_dot_slash(m.group(1).strip()) if m else ""
        if not rel_f or is_test_file(rel_f) or Path(rel_f).suffix.lower() not in CODE_EXTS:
            continue
        # For paired unstaged rename (old deleted + new untracked), compare old vs new line diff directly
        if rel_f in renamed_new_set or rel_f in renamed_old_set:
            continue
        for raw in chunk.splitlines():
            if raw.startswith("+++") or raw.startswith("---") or raw.startswith("diff --git ") or raw.startswith("@@ "):
                continue
            if raw.startswith("+") or raw.startswith("-"):
                body = raw[1:].strip()
                if not body:
                    continue
                if not _IMPORT_OR_REEXPORT_ONLY_LINE_RE.match(body):
                    non_import_logic_loc += 1

    # Also inspect line diffs inside renamed pairs themselves
    for old_p, new_p in renamed_pairs:
        old_txt = _read_ref_text(repo, old_p, compare_ref) if compare_ref else None
        if use_wt:
            new_txt = _read_ref_text(repo, new_p, "WORKTREE")
        else:
            head_ref = rev_range.split("..")[-1].lstrip(".") if rev_range else "HEAD"
            new_txt = _read_ref_text(repo, new_p, head_ref)
        if old_txt is None or new_txt is None:
            continue
        if old_txt == new_txt:
            continue
        for dline in difflib.unified_diff(old_txt.splitlines(), new_txt.splitlines(), n=0):
            if dline.startswith("+++") or dline.startswith("---") or dline.startswith("@@ "):
                continue
            if dline.startswith("+") or dline.startswith("-"):
                body = dline[1:].strip()
                if body and not _IMPORT_OR_REEXPORT_ONLY_LINE_RE.match(body):
                    non_import_logic_loc += 1

    touched_sensitive_or_entry = any(
        _SENSITIVE_OR_ENTRY_MOVE_RE.search(p)
        for pair in renamed_pairs
        for p in pair
    ) or any(_SENSITIVE_OR_ENTRY_MOVE_RE.search(f) for f in modified_files)

    is_rename_only = non_import_logic_loc <= 60
    return {
        "is_rename_only": is_rename_only,
        "renamed_pairs": [[a, b] for a, b in renamed_pairs],
        "renamed_new_paths": sorted(renamed_new_set),
        "non_import_logic_loc": non_import_logic_loc,
        "touched_sensitive_or_entry": touched_sensitive_or_entry,
    }


def collect_diff_context(
    repo: Path,
    base: Optional[str] = "auto",
    head: str = "HEAD",
    worktree: Optional[bool] = None,
    *,
    strict_refs: bool = False,
) -> Dict[str, object]:
    """Collect changed files, internal config policy diffs, rename stats, and unified diff."""
    ctx: Dict[str, object] = {
        "is_git_repo": False,
        "cold_start": False,
        "base": None,
        "base_sha": None,
        "head_sha": None,
        "ref_error": None,
        "base_fallback": False,
        "head": head,
        "use_worktree": False,
        "is_dirty": False,
        "changed_files": [],
        "untracked_files": [],
        "internal_config_files": [],
        "config_diff_by_file": {},
        "rename_only_stats": {
            "is_rename_only": False,
            "renamed_pairs": [],
            "renamed_new_paths": [],
            "non_import_logic_loc": 0,
            "touched_sensitive_or_entry": False,
        },
        "diff_text": "",
    }
    if not is_git_repo(repo):
        return ctx
    ctx["is_git_repo"] = True

    rc_st, st_out, _ = git_run(repo, "status", "--porcelain", "-uall")
    status_lines: List[str] = []
    if rc_st == 0:
        for line in st_out.splitlines():
            if not line.strip():
                continue
            p = _porcelain_line_path(line)
            if is_lockfile_path(p):
                continue
            if is_internal_gate_path(p) and not is_internal_config_path(p):
                continue
            status_lines.append(line)
    is_dirty = len(status_lines) > 0
    ctx["is_dirty"] = is_dirty

    resolved_base, base_info = resolve_base_ref(repo, base, is_dirty=is_dirty, strict_refs=strict_refs)
    ctx["base"] = resolved_base
    ctx["base_sha"] = base_info.get("base_sha")
    ctx["base_fallback"] = bool(base_info.get("base_fallback"))
    ctx["cold_start"] = bool(base_info.get("cold_start"))
    if base_info.get("ref_error"):
        ctx["ref_error"] = base_info["ref_error"]
        return ctx

    head_upper = (head or "HEAD").upper()
    if worktree is True or head_upper == "WORKTREE":
        use_wt = True
    elif worktree is False:
        use_wt = False
    else:
        use_wt = (head_upper == "HEAD") and (is_dirty or ctx["cold_start"])
    ctx["use_worktree"] = use_wt

    if not use_wt:
        head_sha = git_ref_sha(repo, head)
        ctx["head_sha"] = head_sha
        if strict_refs and not head_sha:
            ctx["ref_error"] = f"AUDIT_SHA_UNRESOLVED: head ref '{head}' cannot be resolved locally."
            return ctx
    else:
        ctx["head_sha"] = git_ref_sha(repo, "HEAD")

    untracked: List[str] = []
    untracked_configs: Set[str] = set()
    if use_wt:
        rc_u, u_out, _ = git_run(repo, "ls-files", "--others", "--exclude-standard")
        if rc_u == 0:
            for raw_u in u_out.splitlines():
                u = _strip_dot_slash(raw_u.strip())
                if not u or is_lockfile_path(u):
                    continue
                if is_internal_config_path(u):
                    untracked_configs.add(u)
                elif not is_internal_gate_path(u):
                    untracked.append(u)
    ctx["untracked_files"] = untracked

    # Branch 1: cold start (no commits yet)
    if resolved_base is None:
        files_set: Set[str] = set(untracked)
        cfg_set: Set[str] = set(untracked_configs)
        rc_c, c_names, _ = git_run(repo, "diff", "--cached", "--name-only")
        if rc_c == 0:
            for raw_c in c_names.splitlines():
                cf = _strip_dot_slash(raw_c.strip())
                if not cf or is_lockfile_path(cf):
                    continue
                if is_internal_config_path(cf):
                    cfg_set.add(cf)
                elif not is_internal_gate_path(cf):
                    files_set.add(cf)
        changed_files = sorted(files_set)
        diff_parts = [syn for f in changed_files for syn in (_synthesize_new_file_diff(repo, f),) if syn]
        ctx["changed_files"] = changed_files
        ctx["internal_config_files"] = sorted(cfg_set)
        ctx["config_diff_by_file"] = _collect_targeted_config_diffs(
            repo, sorted(cfg_set), None, None, True, untracked_configs
        )
        ctx["diff_text"] = "".join(diff_parts)
        return ctx

    # Branch 2: worktree-aware diff
    if use_wt:
        compare_ref = resolved_base
        if resolved_base != EMPTY_TREE_SHA:
            rc_mb, mb_out, _ = git_run(repo, "merge-base", resolved_base, "HEAD")
            if rc_mb == 0 and mb_out.strip():
                compare_ref = mb_out.strip()
        rc_n, names_out, _ = git_run(repo, "diff", "--name-only", compare_ref)
        tracked_changed: List[str] = []
        cfg_set = set(untracked_configs)
        if rc_n == 0:
            for raw_f in names_out.splitlines():
                nf = _strip_dot_slash(raw_f.strip())
                if not nf or is_lockfile_path(nf):
                    continue
                if is_internal_config_path(nf):
                    cfg_set.add(nf)
                elif not is_internal_gate_path(nf):
                    tracked_changed.append(nf)
        rc_d, diff_out, _ = git_run(repo, "diff", "-U3", compare_ref, "--", ".", *DIFF_EXCLUDE_PATHSPECS)
        diff_text = diff_out if rc_d == 0 else ""

        all_files = sorted(set(tracked_changed) | set(untracked))
        extra_diffs = [_synthesize_new_file_diff(repo, u) for u in untracked if u not in tracked_changed]
        full_diff = diff_text + "".join(extra_diffs)
        ctx["changed_files"] = all_files
        ctx["internal_config_files"] = sorted(cfg_set)
        ctx["config_diff_by_file"] = _collect_targeted_config_diffs(
            repo, sorted(cfg_set), compare_ref, None, True, untracked_configs
        )
        ctx["diff_text"] = full_diff
        ctx["compare_ref"] = compare_ref
        ctx["rename_only_stats"] = _compute_rename_only_stats(
            repo,
            all_files,
            full_diff,
            compare_ref=compare_ref,
            rev_range=None,
            use_wt=True,
            untracked_files=untracked,
        )
        return ctx

    # Branch 3: committed ref range
    if resolved_base == EMPTY_TREE_SHA:
        rev_range = f"{EMPTY_TREE_SHA}..{head}"
    else:
        if not git_ref_sha(repo, head):
            return ctx
        rev_range = f"{resolved_base}...{head}"

    rc_n, names_out, _ = git_run(repo, "diff", "--name-only", rev_range)
    if rc_n != 0:
        rev_range = f"{resolved_base}..{head}"
        rc_n, names_out, _ = git_run(repo, "diff", "--name-only", rev_range)
    changed_files = []
    cfg_files: List[str] = []
    if rc_n == 0:
        for raw_f in names_out.splitlines():
            nf = _strip_dot_slash(raw_f.strip())
            if not nf or is_lockfile_path(nf):
                continue
            if is_internal_config_path(nf):
                cfg_files.append(nf)
            elif not is_internal_gate_path(nf):
                changed_files.append(nf)
    rc_d, diff_out, _ = git_run(repo, "diff", "-U3", rev_range, "--", ".", *DIFF_EXCLUDE_PATHSPECS)
    full_diff = diff_out if rc_d == 0 else ""
    ctx["changed_files"] = sorted(set(changed_files))
    ctx["internal_config_files"] = sorted(set(cfg_files))
    ctx["config_diff_by_file"] = _collect_targeted_config_diffs(
        repo, sorted(set(cfg_files)), resolved_base, rev_range, False, set()
    )
    ctx["diff_text"] = full_diff
    ctx["compare_ref"] = resolved_base
    ctx["rename_only_stats"] = _compute_rename_only_stats(
        repo,
        ctx["changed_files"],  # type: ignore[arg-type]
        full_diff,
        compare_ref=resolved_base,
        rev_range=rev_range,
        use_wt=False,
        untracked_files=(),
    )
    return ctx


class RepoReader:
    """Cached file reader supporting both git refs and live working tree.

    When `audit_mode=True`, strictly binds reads to `ref` (default `head_sha`) and raises
    `RuntimeError("AUDIT_WORKTREE_FORBIDDEN")` on any attempt to read `WORKTREE` or unresolved `None`.
    """

    def __init__(self, repo: Path, ref: Optional[str] = None, *, audit_mode: bool = False) -> None:
        self.repo = repo.resolve()
        self.ref = ref
        self.audit_mode = bool(audit_mode)
        if self.audit_mode and (not self.ref or self.ref == "WORKTREE"):
            raise RuntimeError("AUDIT_WORKTREE_FORBIDDEN: RepoReader in audit_mode requires an explicit commit ref.")
        self._cache: Dict[Tuple[str, str], Optional[str]] = {}
        self._tree_cache: Dict[str, List[str]] = {}
        self._tree_set_cache: Dict[str, Set[str]] = {}

    def _resolve_ref(self, ref: Optional[str]) -> Optional[str]:
        if self.audit_mode:
            if ref == "WORKTREE":
                raise RuntimeError("AUDIT_WORKTREE_FORBIDDEN: WORKTREE reads are forbidden in audit_mode.")
            eff = ref if ref is not None else self.ref
            if not eff or eff == "WORKTREE":
                raise RuntimeError("AUDIT_WORKTREE_FORBIDDEN: missing git ref in audit_mode.")
            return eff
        return ref if ref is not None else self.ref

    def read(self, ref_or_path: Optional[str], rel_path: Optional[str] = None) -> Optional[str]:
        if rel_path is None:
            if ref_or_path is None:
                if self.audit_mode:
                    raise RuntimeError("AUDIT_WORKTREE_FORBIDDEN: missing path/ref in audit_mode.")
                return None
            eff_ref = self._resolve_ref(None)
            norm = _strip_dot_slash(ref_or_path)
        else:
            if self.audit_mode and ref_or_path is None:
                raise RuntimeError("AUDIT_WORKTREE_FORBIDDEN: explicit ref=None is forbidden in audit_mode.")
            eff_ref = self._resolve_ref(ref_or_path)
            norm = _strip_dot_slash(rel_path)

        key = (eff_ref or "WORKTREE", norm)
        if key in self._cache:
            return self._cache[key]

        content: Optional[str] = None
        if eff_ref is None or eff_ref == "WORKTREE":
            try:
                target = (self.repo / norm).resolve()
                if str(target).startswith(str(self.repo) + os.sep) or target == self.repo:
                    if target.is_file():
                        content = target.read_text(encoding="utf-8", errors="replace")
            except OSError:
                content = None
        elif eff_ref == EMPTY_TREE_SHA:
            content = None
        else:
            rc, out, _ = git_run(self.repo, "show", f"{eff_ref}:{norm}")
            if rc == 0:
                content = out

        self._cache[key] = content
        return content

    def list_tree(self, ref: Optional[str] = None) -> List[str]:
        eff_ref = self._resolve_ref(ref)
        cache_key = eff_ref or "WORKTREE"
        if cache_key in self._tree_cache:
            return self._tree_cache[cache_key]

        paths: List[str] = []
        if eff_ref is None or eff_ref == "WORKTREE":
            skip_dirs = {".git", "node_modules"}
            for root, dirs, files in os.walk(str(self.repo)):
                dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
                for fn in sorted(files):
                    full = Path(root) / fn
                    rel = os.path.relpath(str(full), str(self.repo)).replace("\\", "/")
                    paths.append(_strip_dot_slash(rel))
        elif eff_ref == EMPTY_TREE_SHA:
            paths = []
        else:
            rc, out, _ = git_run(self.repo, "ls-tree", "-r", "--name-only", eff_ref)
            if rc == 0:
                paths = sorted(_strip_dot_slash(p.strip()) for p in out.splitlines() if p.strip())

        self._tree_cache[cache_key] = paths
        self._tree_set_cache[cache_key] = set(paths)
        return paths

    def exists(self, rel_path: str, ref: Optional[str] = None) -> bool:
        eff_ref = self._resolve_ref(ref)
        norm = _strip_dot_slash(rel_path)
        if eff_ref is None or eff_ref == "WORKTREE":
            try:
                target = (self.repo / norm).resolve()
                return (str(target).startswith(str(self.repo) + os.sep) or target == self.repo) and target.is_file()
            except OSError:
                return False
        if eff_ref == EMPTY_TREE_SHA:
            return False
        cache_key = eff_ref
        if cache_key not in self._tree_set_cache:
            self.list_tree(eff_ref)
        return norm in self._tree_set_cache.get(cache_key, set())

    def glob_paths(self, pattern: str, ref: Optional[str] = None) -> List[str]:
        eff_ref = self._resolve_ref(ref)
        clean_pat = _strip_dot_slash(pattern)
        if eff_ref is None or eff_ref == "WORKTREE":
            out: List[str] = []
            try:
                for p in sorted(self.repo.glob(clean_pat)):
                    if p.is_file():
                        out.append(_strip_dot_slash(os.path.relpath(str(p), str(self.repo)).replace("\\", "/")))
            except OSError:
                return []
            return out
        tree = self.list_tree(eff_ref)
        if "**" not in clean_pat:
            return [p for p in tree if _match_simple_glob(p, clean_pat)]
        rx = _glob_pattern_to_regex(clean_pat)
        return [p for p in tree if rx.match(p)]

    def read_json(self, rel_path: str, ref: Optional[str] = None) -> Dict[str, object]:
        eff_ref = self._resolve_ref(ref)
        raw = self.read(eff_ref, rel_path) if eff_ref is not None else self.read(None, rel_path)
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}


def _match_simple_glob(path: str, pattern: str) -> bool:
    p_parts = path.split("/")
    pat_parts = pattern.split("/")
    if len(p_parts) != len(pat_parts):
        return False
    return all(fnmatch.fnmatchcase(pp, pat) for pp, pat in zip(p_parts, pat_parts))


def _glob_pattern_to_regex(pattern: str) -> re.Pattern:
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
    return re.compile("".join(parts))


def _read_ref_text(repo: Path, rel_path: str, ref: Optional[str]) -> Optional[str]:
    norm = _strip_dot_slash(rel_path)
    if ref is None or ref == "WORKTREE":
        abs_p = (repo / norm).resolve()
        try:
            repo_res = repo.resolve()
            if (str(abs_p).startswith(str(repo_res) + os.sep) or abs_p == repo_res) and abs_p.is_file():
                return abs_p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        return None
    if ref == EMPTY_TREE_SHA:
        return None
    rc, out, _ = git_run(repo, "show", f"{ref}:{norm}")
    return out if rc == 0 else None


def _read_module_text(
    repo: Path,
    rel_path: str,
    base_ref: Optional[str],
    *,
    reader: Optional[RepoReader] = None,
    audit_mode: bool = False,
) -> Optional[str]:
    eff_audit = audit_mode or (reader is not None and reader.audit_mode)
    if reader is not None:
        if eff_audit:
            target_ref = base_ref if (base_ref and base_ref != EMPTY_TREE_SHA) else reader.ref
            if not target_ref or target_ref == "WORKTREE":
                raise RuntimeError("AUDIT_WORKTREE_FORBIDDEN: _read_module_text cannot fall back to WORKTREE.")
            return reader.read(target_ref, rel_path)
        if base_ref and base_ref != EMPTY_TREE_SHA:
            from_base = reader.read(base_ref, rel_path)
            if from_base is not None:
                return from_base
        return reader.read("WORKTREE", rel_path)

    if eff_audit:
        if not base_ref or base_ref == "WORKTREE":
            raise RuntimeError("AUDIT_WORKTREE_FORBIDDEN: _read_module_text cannot fall back to WORKTREE.")
        if base_ref == EMPTY_TREE_SHA:
            return None
        return _read_ref_text(repo, rel_path, base_ref)

    if base_ref and base_ref != EMPTY_TREE_SHA:
        from_base = _read_ref_text(repo, rel_path, base_ref)
        if from_base is not None:
            return from_base
    return _read_ref_text(repo, rel_path, "WORKTREE")


def _make_cached_module_reader(
    repo: Path,
    base_ref: Optional[str],
    cache: Dict[str, Optional[str]],
    *,
    reader: Optional[RepoReader] = None,
    audit_mode: bool = False,
) -> Callable[[str], Optional[str]]:
    def _read(rel: str) -> Optional[str]:
        if rel not in cache:
            cache[rel] = _read_module_text(repo, rel, base_ref, reader=reader, audit_mode=audit_mode)
        return cache[rel]
    return _read


def _parse_semver_tuple(name: str) -> Tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", name)]
    return tuple(nums) if nums else (0,)


def _nvm_node_bin_dirs(home: Path) -> List[Path]:
    nvm_root = home / ".nvm" / "versions" / "node"
    if not nvm_root.is_dir():
        return []
    candidates: List[Tuple[Tuple[int, ...], Path]] = []
    try:
        for entry in nvm_root.iterdir():
            if not entry.is_dir():
                continue
            bin_dir = entry / "bin"
            if bin_dir.is_dir():
                candidates.append((_parse_semver_tuple(entry.name), bin_dir))
    except OSError:
        return []
    candidates.sort(key=lambda item: item[0], reverse=True)
    return [candidates[0][1]] if candidates else []


def build_node_env(
    repo: Optional[Path] = None,
    extra_bin_dirs: Optional[Sequence[Path]] = None,
    base_env: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Build a non-login-shell-safe subprocess environment with Node/JS toolchain PATH entries."""
    env = dict(base_env) if base_env is not None else os.environ.copy()
    path_entries: List[str] = []
    seen: Set[str] = set()

    def _append_dir(raw_dir: str, *, require_exists: bool = True) -> None:
        if not raw_dir:
            return
        try:
            p = Path(raw_dir).expanduser()
            if require_exists and not p.is_dir():
                return
            norm = str(p.resolve()) if p.is_dir() else raw_dir
        except OSError:
            if require_exists:
                return
            norm = raw_dir
        if norm not in seen:
            seen.add(norm)
            path_entries.append(norm)

    for extra in extra_bin_dirs or ():
        _append_dir(str(extra), require_exists=True)

    if repo is not None:
        _append_dir(str(Path(repo) / "node_modules" / ".bin"), require_exists=True)

    existing_path = env.get("PATH", "")
    if existing_path:
        for seg in existing_path.split(os.pathsep):
            if seg:
                _append_dir(seg, require_exists=False)

    home = Path.home()
    fallback_dirs: List[Path] = [
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        home / ".volta" / "bin",
        home / ".asdf" / "shims",
        home / ".fnm" / "current" / "bin",
    ]
    fallback_dirs.extend(_nvm_node_bin_dirs(home))

    for fb in fallback_dirs:
        _append_dir(str(fb), require_exists=True)

    env["PATH"] = os.pathsep.join(path_entries)
    return env


def resolve_js_bin(
    name: str,
    pkg_dir: Optional[Path] = None,
    repo_dir: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    """Resolve JS/Node binary: <pkg>/node_modules/.bin -> <repo>/node_modules/.bin -> env PATH."""
    checked: Set[Path] = set()
    for base_d in (pkg_dir, repo_dir):
        if base_d is None:
            continue
        cand = Path(base_d) / "node_modules" / ".bin" / name
        try:
            rp = cand.resolve()
        except OSError:
            rp = cand
        if rp in checked:
            continue
        checked.add(rp)
        if cand.is_file():
            return str(cand)
    search_env = env if env is not None else os.environ
    return shutil.which(name, path=search_env.get("PATH", ""))


def _use_git_reader(reader: Optional[RepoReader], ref: Optional[str]) -> bool:
    if reader is None:
        return False
    if reader.audit_mode:
        return True
    return ref is not None and ref != "WORKTREE"


def _find_workspace_package_jsons(
    repo: Path,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> List[Path]:
    found: List[Path] = []
    seen: Set[str] = set()
    use_r = _use_git_reader(reader, ref)

    def _add_rel(rel: str) -> None:
        norm = _strip_dot_slash(rel)
        if norm in seen:
            return
        if use_r and reader is not None:
            if reader.exists(norm, ref):
                seen.add(norm)
                found.append(repo / norm)
        else:
            p = repo / norm
            if p.is_file():
                seen.add(norm)
                found.append(p)

    _add_rel("package.json")

    patterns: List[str] = ["apps/*", "packages/*", "web/*", "libs/*"]
    if use_r and reader is not None:
        root_data = reader.read_json("package.json", ref)
    else:
        root_pkg = repo / "package.json"
        root_data = _read_json_safe(root_pkg) if root_pkg.is_file() else {}
    ws = root_data.get("workspaces")
    if isinstance(ws, list):
        patterns.extend(str(x) for x in ws if isinstance(x, str))
    elif isinstance(ws, dict) and isinstance(ws.get("packages"), list):
        patterns.extend(str(x) for x in ws["packages"] if isinstance(x, str))

    pnpm_txt: Optional[str] = None
    if use_r and reader is not None:
        pnpm_txt = reader.read(ref, "pnpm-workspace.yaml")
    else:
        pnpm_ws = repo / "pnpm-workspace.yaml"
        if pnpm_ws.is_file():
            try:
                pnpm_txt = pnpm_ws.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pnpm_txt = None
    if pnpm_txt:
        for line in pnpm_txt.splitlines():
            m = re.match(r"^\s*-\s*['\"]?([^'\"#]+)['\"]?", line)
            if m:
                pat = m.group(1).strip()
                if pat and not pat.startswith("!"):
                    patterns.append(pat)

    for pat in patterns:
        clean = pat.rstrip("/")
        if not clean or clean.startswith("!"):
            continue
        if use_r and reader is not None:
            for pkg_rel in reader.glob_paths(f"{clean}/package.json", ref):
                parts = Path(pkg_rel).parts
                if "node_modules" not in parts:
                    _add_rel(pkg_rel)
        else:
            try:
                for sub in sorted(repo.glob(clean)):
                    if sub.is_dir() and sub.name != "node_modules":
                        rel = os.path.relpath(str(sub / "package.json"), str(repo)).replace("\\", "/")
                        _add_rel(rel)
            except OSError:
                continue

    return found


def detect_package_manager(
    repo: Path,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> str:
    use_r = _use_git_reader(reader, ref)

    def _exists(rel: str) -> bool:
        if use_r and reader is not None:
            return reader.exists(rel, ref)
        return (repo / rel).is_file()

    if _exists("pnpm-lock.yaml") or _exists("pnpm-workspace.yaml"):
        return "pnpm"
    if _exists("yarn.lock"):
        return "yarn"
    if _exists("bun.lockb") or _exists("bun.lock"):
        return "bun"
    if _exists("package-lock.json"):
        return "npm"
    root_pkg = reader.read_json("package.json", ref) if (use_r and reader is not None) else _read_json_safe(repo / "package.json")
    pm_field = str(root_pkg.get("packageManager", "")).lower()
    for name in ("pnpm", "yarn", "bun", "npm"):
        if pm_field.startswith(name):
            return name
    return "npm"


def _pm_exec_prefix(pm: str) -> str:
    if pm == "pnpm":
        return "pnpm exec"
    if pm == "yarn":
        return "yarn"
    if pm == "bun":
        return "bunx"
    return "npx"


def _collect_workspace_packages(
    repo: Path,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> List[Dict[str, object]]:
    use_r = _use_git_reader(reader, ref)
    pkg_files = _find_workspace_package_jsons(repo, reader=reader, ref=ref)
    packages: List[Dict[str, object]] = []
    for pf in pkg_files:
        rel_pkg = _strip_dot_slash(os.path.relpath(str(pf), str(repo)).replace("\\", "/"))
        data = reader.read_json(rel_pkg, ref) if (use_r and reader is not None) else _read_json_safe(pf)
        deps: Set[str] = set()
        for field in ("dependencies", "devDependencies", "peerDependencies"):
            val = data.get(field)
            if isinstance(val, dict):
                deps.update(str(k) for k in val.keys())
        rel_dir = os.path.relpath(str(pf.parent), str(repo)).replace("\\", "/")
        if rel_dir in ("", "."):
            rel_dir = "."
        scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
        ts_rel = "tsconfig.json" if rel_dir == "." else f"{rel_dir}/tsconfig.json"
        has_ts = reader.exists(ts_rel, ref) if (use_r and reader is not None) else (pf.parent / "tsconfig.json").is_file()
        packages.append({
            "rel_dir": rel_dir,
            "name": str(data.get("name", rel_dir)),
            "scripts": scripts,
            "deps": sorted(deps),
            "has_tsconfig": has_ts,
        })
    return packages


def _resolve_file_package_dir(rel_path: str, packages: Sequence[Dict[str, object]]) -> str:
    """Map a repo-relative file path to its owning workspace package rel_dir (longest match, else '.')."""
    norm = _strip_dot_slash(rel_path)
    best = "."
    best_len = 0
    for p in packages:
        rd = str(p.get("rel_dir", ".")).replace("\\", "/").strip("/")
        if not rd or rd == ".":
            continue
        if norm == rd or norm.startswith(rd + "/"):
            if len(rd) > best_len:
                best = rd
                best_len = len(rd)
    return best


def find_touched_shared_packages(
    repo: Path,
    changed_files: Sequence[str],
    packages: Optional[Sequence[Dict[str, object]]] = None,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> Tuple[List[str], List[str]]:
    """Find touched workspace sub-packages depended on by sibling packages and their downstream consumers."""
    pkg_list = (
        list(packages)
        if packages is not None
        else _collect_workspace_packages(Path(repo), reader=reader, ref=ref)
    )
    sub_packages = [p for p in pkg_list if str(p.get("rel_dir", ".")) != "."]
    if len(sub_packages) < 2 or not changed_files:
        return [], []

    clean_files = [
        _strip_dot_slash(f)
        for f in changed_files
        if f and not is_internal_gate_path(f) and not is_lockfile_path(f)
    ]
    if not clean_files:
        return [], []

    touched_sub_dirs: Set[str] = {
        d for d in (_resolve_file_package_dir(f, pkg_list) for f in clean_files) if d != "."
    }
    if not touched_sub_dirs:
        return [], []

    name_to_dir: Dict[str, str] = {}
    for p in sub_packages:
        pname = str(p.get("name", "")).strip()
        pdir = str(p.get("rel_dir", "."))
        if pname and pdir != ".":
            name_to_dir[pname] = pdir

    dependents_of: Dict[str, Set[str]] = {str(p["rel_dir"]): set() for p in sub_packages}
    for consumer in sub_packages:
        c_dir = str(consumer.get("rel_dir", "."))
        c_deps = {str(d).strip() for d in (consumer.get("deps") or []) if str(d).strip()}
        for dep_name in c_deps:
            prov_dir = name_to_dir.get(dep_name)
            if prov_dir and prov_dir != c_dir:
                dependents_of[prov_dir].add(c_dir)

    shared_set: Set[str] = {d for d in touched_sub_dirs if dependents_of.get(d)}
    if not shared_set:
        return [], []

    downstream_set: Set[str] = set()
    queue: List[str] = sorted(shared_set)
    visited: Set[str] = set(shared_set)
    while queue:
        cur = queue.pop(0)
        for consumer_dir in sorted(dependents_of.get(cur, ())):
            if consumer_dir not in touched_sub_dirs:
                downstream_set.add(consumer_dir)
            if consumer_dir not in visited:
                visited.add(consumer_dir)
                queue.append(consumer_dir)

    return sorted(shared_set), sorted(downstream_set)
