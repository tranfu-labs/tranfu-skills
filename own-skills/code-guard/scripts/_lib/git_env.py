"""Git topology, diff collection, cached RepoReader, Node env & Monorepo workspace helpers (Python 3.9+ stdlib only)."""
from __future__ import annotations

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


def _strip_dot_slash(rel_path: str) -> str:
    norm = rel_path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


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


def _is_ignored_diff_file(rel_path: str) -> bool:
    if is_internal_gate_path(rel_path):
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


def _has_origin_remote_refs(repo: Path) -> bool:
    rc, out, _ = git_run(repo, "for-each-ref", "--count=1", "refs/remotes/origin/")
    return rc == 0 and bool(out.strip())


def _is_worktree_dirty(repo: Path) -> bool:
    rc_st, st_out, _ = git_run(repo, "status", "--porcelain", "-uall")
    if rc_st != 0:
        return False
    return any(
        l.strip()
        and not is_internal_gate_path(_porcelain_line_path(l))
        and not is_lockfile_path(_porcelain_line_path(l))
        for l in st_out.splitlines()
    )


def resolve_base_ref(
    repo: Path,
    requested_base: Optional[str] = "auto",
    *,
    is_dirty: Optional[bool] = None,
) -> Tuple[Optional[str], Dict[str, object]]:
    """Resolve base git ref safely without crashing on origin/master or cold-start repos.

    When no origin/* remote exists, the repo is clean, HEAD is on local main/master with
    main/master == HEAD, and HEAD~1 exists, falls back to HEAD~1 so a freshly committed
    local single-branch change is never masked as an empty-diff false-green.
    When origin/main (or origin/master) exists and HEAD == origin/main, preserves the
    legitimate empty diff.
    """
    info: Dict[str, object] = {
        "requested_base": requested_base or "auto",
        "base_fallback": False,
        "cold_start": False,
    }
    head_sha = git_ref_sha(repo, "HEAD")
    if not head_sha:
        info["cold_start"] = True
        return None, info

    req = (requested_base or "").strip()
    if req and req.lower() != "auto":
        sha = git_ref_sha(repo, req)
        if sha:
            info["base_sha"] = sha
            return req, info
        info["base_fallback"] = True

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


def _synthesize_new_file_diff(repo: Path, rel_path: str) -> str:
    if _is_ignored_diff_file(rel_path):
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


def collect_diff_context(
    repo: Path,
    base: Optional[str] = "auto",
    head: str = "HEAD",
    worktree: Optional[bool] = None,
) -> Dict[str, object]:
    """Collect changed files and unified diff (worktree-aware by default)."""
    ctx: Dict[str, object] = {
        "is_git_repo": False,
        "cold_start": False,
        "base": None,
        "base_sha": None,
        "base_fallback": False,
        "head": head,
        "use_worktree": False,
        "is_dirty": False,
        "changed_files": [],
        "untracked_files": [],
        "diff_text": "",
    }
    if not is_git_repo(repo):
        return ctx
    ctx["is_git_repo"] = True

    rc_st, st_out, _ = git_run(repo, "status", "--porcelain", "-uall")
    status_lines = [
        l for l in st_out.splitlines()
        if l.strip()
        and not is_internal_gate_path(_porcelain_line_path(l))
        and not is_lockfile_path(_porcelain_line_path(l))
    ] if rc_st == 0 else []
    is_dirty = len(status_lines) > 0
    ctx["is_dirty"] = is_dirty

    resolved_base, base_info = resolve_base_ref(repo, base, is_dirty=is_dirty)
    ctx["base"] = resolved_base
    ctx["base_sha"] = base_info.get("base_sha")
    ctx["base_fallback"] = bool(base_info.get("base_fallback"))
    ctx["cold_start"] = bool(base_info.get("cold_start"))

    head_upper = (head or "HEAD").upper()
    if worktree is True or head_upper == "WORKTREE":
        use_wt = True
    elif worktree is False:
        use_wt = False
    else:
        use_wt = (head_upper == "HEAD") and (is_dirty or ctx["cold_start"])
    ctx["use_worktree"] = use_wt

    untracked: List[str] = []
    if use_wt:
        rc_u, u_out, _ = git_run(repo, "ls-files", "--others", "--exclude-standard")
        if rc_u == 0:
            untracked = [
                f.strip() for f in u_out.splitlines()
                if f.strip() and not is_internal_gate_path(f.strip()) and not is_lockfile_path(f.strip())
            ]
    ctx["untracked_files"] = untracked

    if resolved_base is None:
        files_set: Set[str] = set(untracked)
        rc_c, c_names, _ = git_run(repo, "diff", "--cached", "--name-only")
        if rc_c == 0:
            files_set.update(
                f.strip() for f in c_names.splitlines()
                if f.strip() and not is_internal_gate_path(f.strip()) and not is_lockfile_path(f.strip())
            )
        changed_files = sorted(files_set)
        diff_parts: List[str] = []
        for f in changed_files:
            syn = _synthesize_new_file_diff(repo, f)
            if syn:
                diff_parts.append(syn)
        ctx["changed_files"] = changed_files
        ctx["diff_text"] = "".join(diff_parts)
        return ctx

    if use_wt:
        compare_ref = resolved_base
        if resolved_base != EMPTY_TREE_SHA:
            rc_mb, mb_out, _ = git_run(repo, "merge-base", resolved_base, "HEAD")
            if rc_mb == 0 and mb_out.strip():
                compare_ref = mb_out.strip()
        rc_n, names_out, _ = git_run(repo, "diff", "--name-only", compare_ref)
        tracked_changed = [
            f.strip() for f in names_out.splitlines()
            if f.strip() and not is_internal_gate_path(f.strip()) and not is_lockfile_path(f.strip())
        ] if rc_n == 0 else []
        rc_d, diff_out, _ = git_run(repo, "diff", "-U3", compare_ref, "--", ".", *DIFF_EXCLUDE_PATHSPECS)
        diff_text = diff_out if rc_d == 0 else ""

        all_files = sorted(set(tracked_changed) | set(untracked))
        extra_diffs = [_synthesize_new_file_diff(repo, u) for u in untracked if u not in tracked_changed]
        ctx["changed_files"] = all_files
        ctx["diff_text"] = diff_text + "".join(extra_diffs)
        ctx["compare_ref"] = compare_ref
        return ctx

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
    changed_files = [
        f.strip() for f in names_out.splitlines()
        if f.strip() and not is_internal_gate_path(f.strip()) and not is_lockfile_path(f.strip())
    ] if rc_n == 0 else []
    rc_d, diff_out, _ = git_run(repo, "diff", "-U3", rev_range, "--", ".", *DIFF_EXCLUDE_PATHSPECS)
    ctx["changed_files"] = changed_files
    ctx["diff_text"] = diff_out if rc_d == 0 else ""
    ctx["compare_ref"] = resolved_base
    return ctx


class RepoReader:
    """Cached file reader supporting both git refs and live working tree."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo.resolve()
        self._cache: Dict[Tuple[str, str], Optional[str]] = {}

    def read(self, ref: Optional[str], rel_path: str) -> Optional[str]:
        norm = _strip_dot_slash(rel_path)
        key = (ref or "WORKTREE", norm)
        if key in self._cache:
            return self._cache[key]

        content: Optional[str] = None
        if ref is None or ref == "WORKTREE":
            try:
                target = (self.repo / norm).resolve()
                if str(target).startswith(str(self.repo) + os.sep) or target == self.repo:
                    if target.is_file():
                        content = target.read_text(encoding="utf-8", errors="replace")
            except OSError:
                content = None
        elif ref == EMPTY_TREE_SHA:
            content = None
        else:
            rc, out, _ = git_run(self.repo, "show", f"{ref}:{norm}")
            if rc == 0:
                content = out

        self._cache[key] = content
        return content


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


def _read_module_text(repo: Path, rel_path: str, base_ref: Optional[str]) -> Optional[str]:
    if base_ref and base_ref != EMPTY_TREE_SHA:
        from_base = _read_ref_text(repo, rel_path, base_ref)
        if from_base is not None:
            return from_base
    return _read_ref_text(repo, rel_path, "WORKTREE")


def _make_cached_module_reader(
    repo: Path,
    base_ref: Optional[str],
    cache: Dict[str, Optional[str]],
) -> Callable[[str], Optional[str]]:
    def _read(rel: str) -> Optional[str]:
        if rel not in cache:
            cache[rel] = _read_module_text(repo, rel, base_ref)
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


def _find_workspace_package_jsons(repo: Path) -> List[Path]:
    found: List[Path] = []
    seen: Set[Path] = set()

    def _add(p: Path) -> None:
        if p.is_file():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(p)

    root_pkg = repo / "package.json"
    _add(root_pkg)

    patterns: List[str] = ["apps/*", "packages/*", "web/*", "libs/*"]
    root_data = _read_json_safe(root_pkg) if root_pkg.is_file() else {}
    ws = root_data.get("workspaces")
    if isinstance(ws, list):
        patterns.extend(str(x) for x in ws if isinstance(x, str))
    elif isinstance(ws, dict) and isinstance(ws.get("packages"), list):
        patterns.extend(str(x) for x in ws["packages"] if isinstance(x, str))

    pnpm_ws = repo / "pnpm-workspace.yaml"
    if pnpm_ws.is_file():
        try:
            for line in pnpm_ws.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r"^\s*-\s*['\"]?([^'\"#]+)['\"]?", line)
                if m:
                    pat = m.group(1).strip()
                    if pat and not pat.startswith("!"):
                        patterns.append(pat)
        except OSError:
            pass

    for pat in patterns:
        clean = pat.rstrip("/")
        if not clean or clean.startswith("!"):
            continue
        try:
            for sub in sorted(repo.glob(clean)):
                if sub.is_dir() and sub.name != "node_modules":
                    _add(sub / "package.json")
        except OSError:
            continue

    return found


def detect_package_manager(repo: Path) -> str:
    if (repo / "pnpm-lock.yaml").is_file() or (repo / "pnpm-workspace.yaml").is_file():
        return "pnpm"
    if (repo / "yarn.lock").is_file():
        return "yarn"
    if (repo / "bun.lockb").is_file() or (repo / "bun.lock").is_file():
        return "bun"
    if (repo / "package-lock.json").is_file():
        return "npm"
    root_pkg = _read_json_safe(repo / "package.json")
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


def _collect_workspace_packages(repo: Path) -> List[Dict[str, object]]:
    pkg_files = _find_workspace_package_jsons(repo)
    packages: List[Dict[str, object]] = []
    for pf in pkg_files:
        data = _read_json_safe(pf)
        deps: Set[str] = set()
        for field in ("dependencies", "devDependencies", "peerDependencies"):
            val = data.get(field)
            if isinstance(val, dict):
                deps.update(str(k) for k in val.keys())
        rel_dir = os.path.relpath(str(pf.parent), str(repo)).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = "."
        scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
        packages.append({
            "rel_dir": rel_dir,
            "name": str(data.get("name", rel_dir)),
            "scripts": scripts,
            "deps": sorted(deps),
            "has_tsconfig": (pf.parent / "tsconfig.json").is_file(),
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
) -> Tuple[List[str], List[str]]:
    """Find touched workspace sub-packages depended on by sibling packages and their downstream consumers."""
    pkg_list = list(packages) if packages is not None else _collect_workspace_packages(Path(repo))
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
