#!/usr/bin/env python3
"""
PR-executable deterministic gate for codebase-slim.
Designed to run in CI / pre-merge hooks with zero LLM dependency.

Checks:
1. Phase test-lock guard: in --phase code (S1/S2), blocks edits to test files or test assertions.
2. Zone boundary guard: blocks illegal cross-zone imports (e.g. UI -> store/db, lib -> pages/containers).
3. Cycle (SCC) guard: detects circular module dependencies in target root.
4. Escape-hatch guard: blocks newly added @ts-ignore / eslint-disable / `: any` / `# noqa` in diff.
5. Outputs machine-readable JSON + concise summary for PR comments.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

TEST_FILE_RE = re.compile(
    r"(^|/)(test_[^/]+\.py|[^/]+_test\.(go|py|ts|tsx|js|jsx)|[^/]+\.(test|spec)\.(ts|tsx|js|jsx))$"
)
DEV_SUPPORT_RE = re.compile(
    r"(\.(stories|shots)\.(ts|tsx|js|jsx)$|(^|/)(storybook|screenshots|mock|mocks|fixtures|__mocks__|dev)(/|$)|\.fake\.(ts|tsx|js|jsx)$)"
)
TS_IMPORT_RE = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\)"""
)
ESCAPE_HATCH_RE = re.compile(
    r"(@ts-ignore|@ts-expect-error|eslint-disable|\bas\s+any\b|:\s*any\b|#\s*noqa\b|#\s*type:\s*ignore)"
)
EXPORT_TYPE_DEF_RE = re.compile(
    r"^\s*export\s+(?:interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b", re.M
)

# Default forbidden cross-zone dependency rules: (from_zone, to_zone)
DEFAULT_FORBIDDEN_EDGES = [
    ("lib", "pages"),
    ("lib", "containers"),
    ("lib", "components"),
    ("lib", "store"),
    ("components", "pages"),
    ("components", "containers"),
    ("board", "pages"),
    ("board", "containers"),
    ("board", "components"),
    ("rank", "pages"),
    ("rank", "containers"),
    ("rank", "components"),
    ("kline", "pages"),
    ("kline", "containers"),
]


def run_git(args: List[str], cwd: Path) -> str:
    res = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False
    )
    if res.returncode != 0:
        return ""
    return res.stdout


def classify_zone(rel_path: str) -> str:
    parts = Path(rel_path).parts
    for p in ("pages", "containers", "components", "store", "push", "board", "rank", "kline", "lib", "api", "internal"):
        if p in parts:
            return p
    return parts[0] if parts else "root"


def is_test_file(rel_path: str) -> bool:
    return bool(TEST_FILE_RE.search(rel_path.replace("\\", "/")))


def is_dev_support_file(rel_path: str) -> bool:
    return bool(DEV_SUPPORT_RE.search(rel_path.replace("\\", "/")))


def classify_file_kind(rel_path: str) -> str:
    if is_test_file(rel_path):
        return "test"
    if is_dev_support_file(rel_path):
        return "dev_support"
    return "prod"


def parse_imports(file_path: Path, root: Path) -> List[str]:
    try:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    suffix = file_path.suffix.lower()
    resolved: List[str] = []

    if suffix in {".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs"}:
        # Resolve both relative ('./', '../') and '@/' alias imports (mapped to nearest src/ dir)
        src_root = find_nearest_src_dir(file_path, root)
        for m in TS_IMPORT_RE.finditer(text):
            spec = m.group(1) or m.group(2)
            if not spec:
                continue
            if spec.startswith("."):
                target = resolve_ts_relative(file_path.parent, spec, root)
            elif spec.startswith("@/") and src_root is not None:
                target = resolve_ts_relative(src_root, spec[2:], root)
            else:
                continue
            if target:
                resolved.append(target)
    elif suffix == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return []
        for node in ast.walk(tree):
            mod = None
            if isinstance(node, ast.Import):
                for alias in node.names:
                    mod = alias.name
                    t = resolve_py_module(file_path.parent, mod, root)
                    if t:
                        resolved.append(t)
            elif isinstance(node, ast.ImportFrom) and node.module:
                t = resolve_py_module(file_path.parent, node.module, root)
                if t:
                    resolved.append(t)
    return sorted(set(resolved))


def find_nearest_src_dir(file_path: Path, root: Path) -> Path | None:
    cur = file_path.resolve().parent
    root_res = root.resolve()
    while True:
        if cur.name == "src" and cur.is_dir():
            return cur
        if cur == root_res or cur.parent == cur:
            return None
        cur = cur.parent


def resolve_ts_relative(base_dir: Path, spec: str, root: Path) -> str | None:
    raw = (base_dir / spec).resolve()
    candidates = [
        raw,
        *[Path(f"{raw}{ext}") for ext in (".ts", ".tsx", ".js", ".jsx")],
        *[raw / f"index{ext}" for ext in (".ts", ".tsx", ".js", ".jsx")],
    ]
    for c in candidates:
        if c.is_file():
            try:
                return c.relative_to(root.resolve()).as_posix()
            except ValueError:
                return None
    return None


def resolve_py_module(base_dir: Path, mod: str, root: Path) -> str | None:
    parts = mod.split(".")
    for base in (base_dir, root):
        c1 = (base / Path(*parts)).with_suffix(".py")
        c2 = base / Path(*parts) / "__init__.py"
        for c in (c1, c2):
            if c.is_file():
                try:
                    return c.resolve().relative_to(root.resolve()).as_posix()
                except ValueError:
                    return None
    return None


def tarjan_scc(graph: Dict[str, List[str]]) -> List[List[str]]:
    index = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    sccs: List[List[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)
        for w in graph.get(v, []):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: List[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    for node in sorted(graph.keys()):
        if node not in indices:
            strongconnect(node)
    return sccs


def collect_source_files(target_dir: Path, root: Path) -> List[Path]:
    files: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(target_dir):
        dirnames[:] = [
            d for d in dirnames
            if d not in {"node_modules", ".git", "dist", "build", "__pycache__", ".venv", "storybook-static"}
        ]
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix.lower() in {".ts", ".tsx", ".js", ".jsx", ".py"}:
                files.append(p)
    return sorted(files)


def inspect_diff(
    repo_root: Path, base_ref: str | None, target_rel: str | None = None
) -> Tuple[List[str], Dict[str, int], List[Dict[str, object]], List[Dict[str, str]], List[Tuple[str, str]]]:
    diff_args = ["diff", "--numstat"]
    patch_args = ["diff", "-U0"]
    if base_ref:
        diff_args.append(base_ref)
        patch_args.append(base_ref)
    if target_rel:
        diff_args.extend(["--", target_rel])
        patch_args.extend(["--", target_rel])

    numstat = run_git(diff_args, repo_root)
    changed_files: List[str] = []
    file_deltas: List[Dict[str, object]] = []
    delta = {
        "prod_added": 0, "prod_deleted": 0,
        "dev_support_added": 0, "dev_support_deleted": 0,
        "test_added": 0, "test_deleted": 0,
    }
    for line in numstat.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added_s, del_s, path = parts
        added = int(added_s) if added_s.isdigit() else 0
        deleted = int(del_s) if del_s.isdigit() else 0
        changed_files.append(path)
        kind = classify_file_kind(path)
        cur_path = repo_root / path
        after_loc = len(cur_path.read_text(encoding="utf-8", errors="ignore").splitlines()) if cur_path.is_file() else 0
        before_loc = after_loc - added + deleted
        file_deltas.append({
            "file": path,
            "kind": kind,
            "before_loc": before_loc,
            "after_loc": after_loc,
            "added": added,
            "deleted": deleted,
            "net": added - deleted,
        })
        if kind == "test":
            delta["test_added"] += added
            delta["test_deleted"] += deleted
        elif kind == "dev_support":
            delta["dev_support_added"] += added
            delta["dev_support_deleted"] += deleted
        else:
            delta["prod_added"] += added
            delta["prod_deleted"] += deleted

    patch = run_git(patch_args, repo_root)
    escape_hits: List[Dict[str, str]] = []
    added_type_defs: List[Tuple[str, str]] = []
    cur_file = ""
    for line in patch.splitlines():
        if line.startswith("+++ b/"):
            cur_file = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            if cur_file and not is_test_file(cur_file):
                content = line[1:]
                m = ESCAPE_HATCH_RE.search(content)
                if m:
                    escape_hits.append({"file": cur_file, "match": m.group(1), "line": content.strip()[:120]})
                tm = EXPORT_TYPE_DEF_RE.match(content)
                if tm:
                    added_type_defs.append((cur_file, tm.group(1)))

    return changed_files, delta, file_deltas, escape_hits, added_type_defs


def build_markdown_table(file_deltas: List[Dict[str, object]]) -> str:
    if not file_deltas:
        return "| 文件 | 类型 | 改前 LOC | 改后 LOC | 变更 |\n| :--- | :---: | :---: | :---: | :---: |\n| (无改动) | - | 0 | 0 | 0 |"
    lines = [
        "| 文件 | 类型 | 改前 LOC | 改后 LOC | 变更（+增/-删 / 净值） |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for d in file_deltas:
        net = int(d["net"])
        net_s = f"+{net}" if net > 0 else str(net)
        lines.append(
            f"| `{d['file']}` | {d['kind']} | {d['before_loc']} | {d['after_loc']} | +{d['added']}/-{d['deleted']} ({net_s}) |"
        )
    for kind, label in (
        ("prod", "**生产代码小计**"),
        ("dev_support", "**开发辅助/预览小计 (stories/mock)**"),
        ("test", "**测试代码小计**"),
        (None, "**总计**"),
    ):
        sub = [d for d in file_deltas if kind is None or d["kind"] == kind]
        if not sub:
            continue
        b = sum(int(d["before_loc"]) for d in sub)
        a = sum(int(d["after_loc"]) for d in sub)
        add = sum(int(d["added"]) for d in sub)
        dele = sum(int(d["deleted"]) for d in sub)
        net = add - dele
        net_s = f"+{net}" if net > 0 else str(net)
        lines.append(f"| {label} | {kind or 'all'} | {b} | {a} | +{add}/-{dele} (**{net_s}**) |")
    return "\n".join(lines)


def detect_dual_ssot_types(
    repo_root: Path, scope_dir: Path, added_type_defs: List[Tuple[str, str]]
) -> List[Dict[str, object]]:
    if not added_type_defs:
        return []
    all_defs: Dict[str, List[str]] = defaultdict(list)
    for f in collect_source_files(scope_dir, repo_root):
        rel = f.resolve().relative_to(repo_root).as_posix()
        if is_test_file(rel):
            continue
        try:
            txt = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for name in set(EXPORT_TYPE_DEF_RE.findall(txt)):
            all_defs[name].append(rel)

    dups: List[Dict[str, object]] = []
    seen: Set[str] = set()
    for _file, name in added_type_defs:
        if name in seen:
            continue
        seen.add(name)
        files = sorted(set(all_defs.get(name, [])))
        if len(files) > 1:
            dups.append({"symbol": name, "files": files})
    return dups


def main() -> int:
    ap = argparse.ArgumentParser(description="PR-executable deterministic gate for codebase-slim")
    ap.add_argument("--root", default=".", help="Repository root")
    ap.add_argument("--target", required=True, help="Target directory to check topology/boundaries (relative to root)")
    ap.add_argument("--scope", default=None, help="Wider scope for dual-SSOT type check (default: auto parent src dir)")
    ap.add_argument("--phase", choices=["code", "tests", "all"], default="all",
                    help="code: block test edits (S1/S2); tests: allow test edits (S3); all: PR-level combined check")
    ap.add_argument("--base-ref", default=None, help="Git base ref for diff (default: working tree vs HEAD)")
    ap.add_argument("--json-out", default=None, help="Optional path to write JSON report")
    ap.add_argument("--markdown-table", action="store_true", help="Print exact git-derived Markdown LOC delta table")
    args = ap.parse_args()

    repo_root = Path(args.root).resolve()
    target_dir = (repo_root / args.target).resolve()
    if not target_dir.exists():
        print(f"[pr_gate] target not found: {target_dir}", file=sys.stderr)
        return 2

    if args.scope:
        scope_dir = (repo_root / args.scope).resolve()
    else:
        # Auto-widen to nearest `src` directory or target parent for dual-SSOT check
        parts = Path(args.target).parts
        if "src" in parts:
            idx = parts.index("src")
            scope_dir = (repo_root / Path(*parts[: idx + 1])).resolve()
        else:
            scope_dir = target_dir

    files = collect_source_files(target_dir, repo_root)
    graph: Dict[str, List[str]] = {}
    boundary_violations: List[Dict[str, str]] = []
    forbidden_set = set(DEFAULT_FORBIDDEN_EDGES)

    for f in files:
        rel = f.resolve().relative_to(repo_root).as_posix()
        if is_test_file(rel):
            continue
        imports = parse_imports(f, repo_root)
        graph[rel] = [imp for imp in imports if not is_test_file(imp)]
        z_from = classify_zone(rel)
        for imp in graph[rel]:
            z_to = classify_zone(imp)
            if (z_from, z_to) in forbidden_set:
                boundary_violations.append({"from": rel, "to": imp, "rule": f"{z_from} -> {z_to}"})

    cycles = tarjan_scc(graph)
    changed_files, delta, file_deltas, escape_hits, added_type_defs = inspect_diff(repo_root, args.base_ref, args.target)
    dual_ssot_types = detect_dual_ssot_types(repo_root, scope_dir, added_type_defs)
    md_table = build_markdown_table(file_deltas)

    test_lock_violations: List[str] = []
    if args.phase == "code":
        for cf in changed_files:
            if is_test_file(cf):
                test_lock_violations.append(cf)

    failures: List[str] = []
    if test_lock_violations:
        failures.append(f"Phase 'code' forbids modifying test files: {test_lock_violations}")
    if boundary_violations:
        failures.append(f"Boundary violations detected: {len(boundary_violations)}")
    if cycles:
        failures.append(f"Circular dependencies detected (SCC > 1): {len(cycles)}")
    if escape_hits:
        failures.append(f"New lint/type escape hatches added: {len(escape_hits)}")
    if dual_ssot_types:
        failures.append(f"Duplicate exported type/interface (dual-SSOT) introduced: {dual_ssot_types}")

    report = {
        "pass": len(failures) == 0,
        "phase": args.phase,
        "target": args.target,
        "scope": scope_dir.relative_to(repo_root).as_posix(),
        "files_scanned": len(graph),
        "changed_files": changed_files,
        "delta": delta,
        "file_deltas": file_deltas,
        "markdown_table": md_table,
        "failures": failures,
        "test_lock_violations": test_lock_violations,
        "boundary_violations": boundary_violations,
        "cycles": cycles,
        "escape_hatch_hits": escape_hits,
        "dual_ssot_types": dual_ssot_types,
    }

    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    status = "PASS" if report["pass"] else "FAIL"
    print(f"[pr_gate] {status} | target={args.target} | phase={args.phase} | files={len(graph)} | "
          f"prod_delta=+{delta['prod_added']}/-{delta['prod_deleted']} | "
          f"test_delta=+{delta['test_added']}/-{delta['test_deleted']}")
    for f_msg in failures:
        print(f"  - FAIL: {f_msg}")
    if args.markdown_table:
        print("\n" + md_table)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
