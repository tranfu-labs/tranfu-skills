#!/usr/bin/env python3
"""
Agent-executable deterministic diagnosis toolkit for codebase-slim.
Provides hard topology, Chesterton's Fence git history, and co-change coupling evidence
so the Agent never guesses about dead code, pass-through layers, or historical defenses.

Subcommands:
  topology     Analyze colored module dependency graph (orphans, same-zone 1-in-1-out pass-throughs, hubs, cycles, unused exports).
  blame-fence  Run git blame / git log history lookup on a file + line range before deleting defensive logic.
  cochange     Analyze git co-change coupling over recent commits to spot hidden coupling or pseudo-shared utils.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Set

# Reuse graph primitives from pr_gate.py
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_gate import classify_zone, collect_source_files, is_test_file, parse_imports, tarjan_scc  # noqa: E402

EXPORT_TS_RE = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:function|const|let|var|class|type|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.M,
)
EXPORT_TS_TYPE_RE = re.compile(
    r"^\s*export\s+(?:type|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\b", re.M
)
EXPORT_TS_SIG_LINE_RE = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:function|const|let|var|class)\b[^\n]*", re.M
)
DEF_PY_RE = re.compile(r"^(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
BOUNDARY_KEYWORDS = ("api", "http", "fetch", "ws", "socket", "sql", "db", "auth", "cred", "router", "push", "store")


def is_boundary_file(rel_path: str) -> bool:
    low = rel_path.lower()
    return any(k in low for k in BOUNDARY_KEYWORDS)


def cmd_topology(args: argparse.Namespace) -> int:
    repo_root = Path(args.root).resolve()
    if args.scope:
        scope_dir = (repo_root / args.scope).resolve()
    else:
        # Auto-widen to top-level workspace dir (e.g. web/ includes web/mock/!) to avoid false-positive dead exports
        first_part = Path(args.target).parts[0] if Path(args.target).parts else "."
        scope_dir = (repo_root / first_part).resolve()
    target_dir = (repo_root / args.target).resolve()

    all_files = collect_source_files(scope_dir, repo_root)
    target_prefix = target_dir.relative_to(repo_root).as_posix().rstrip("/") + "/"

    graph: Dict[str, List[str]] = {}
    in_deg: Dict[str, List[str]] = defaultdict(list)
    test_refs: Dict[str, List[str]] = defaultdict(list)
    all_texts: Dict[str, str] = {}

    for f in all_files:
        rel = f.resolve().relative_to(repo_root).as_posix()
        try:
            all_texts[rel] = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            all_texts[rel] = ""
        imports = parse_imports(f, repo_root)
        if is_test_file(rel):
            for imp in imports:
                test_refs[imp].append(rel)
            continue
        graph[rel] = [imp for imp in imports if not is_test_file(imp)]
        for imp in graph[rel]:
            in_deg[imp].append(rel)

    target_prod = [r for r in sorted(graph.keys()) if r.startswith(target_prefix) or r == target_prefix.rstrip("/")]
    target_tests = [r for r in sorted(all_texts.keys()) if is_test_file(r) and r.startswith(target_prefix)]

    orphans: List[Dict[str, object]] = []
    passthrough_candidates: List[Dict[str, object]] = []
    hubs: List[Dict[str, object]] = []
    dead_internal_candidates: List[Dict[str, object]] = []
    test_only_cross_module_exports: List[Dict[str, object]] = []

    for rel in target_prod:
        callers = in_deg.get(rel, [])
        callees = graph.get(rel, [])
        loc = len(all_texts[rel].splitlines())
        zone = classify_zone(rel)
        boundary = is_boundary_file(rel)

        # Orphan check (excluding index/main/entry/router files)
        base = Path(rel).name.lower()
        if len(callers) == 0 and not any(k in base for k in ("main.", "index.", "app.", "router.", "cli.")):
            orphans.append({"file": rel, "loc": loc, "test_callers": test_refs.get(rel, [])})

        # Same-zone 1-in-1-out pass-through candidate (never cross-boundary)
        if len(callers) == 1 and len(callees) == 1 and not boundary:
            c_in_zone = classify_zone(callers[0])
            c_out_zone = classify_zone(callees[0])
            if c_in_zone == zone == c_out_zone:
                passthrough_candidates.append({
                    "file": rel,
                    "zone": zone,
                    "loc": loc,
                    "caller": callers[0],
                    "callee": callees[0],
                })

        # Hub node (high fan-in AND high fan-out)
        if len(callers) >= 4 and len(callees) >= 4:
            hubs.append({"file": rel, "fan_in": len(callers), "fan_out": len(callees), "loc": loc})

        # Unused symbol export check (distinguish truly dead/self-test-only vs cross-module test refs)
        text = all_texts[rel]
        symbols: List[str] = []
        exported_types: Set[str] = set()
        exported_sig_blob = ""
        if rel.endswith((".ts", ".tsx", ".js", ".jsx")):
            symbols = EXPORT_TS_RE.findall(text)
            exported_types = set(EXPORT_TS_TYPE_RE.findall(text))
            exported_sig_blob = "\n".join(EXPORT_TS_SIG_LINE_RE.findall(text))
        elif rel.endswith(".py"):
            symbols = [s for s in DEF_PY_RE.findall(text) if not s.startswith("_")]

        is_wire_types = base in {"types.ts", "wire.ts", "schema.ts", "protocol.ts"}
        for sym in sorted(set(symbols)):
            pat = re.compile(rf"\b{re.escape(sym)}\b")
            # TS4023 guard: exported types referenced in any exported function/const/class signature are public contracts!
            if sym in exported_types and pat.search(exported_sig_blob):
                continue
            external_prod_refs = 0
            same_dir_test_refs: List[str] = []
            cross_dir_test_refs: List[str] = []
            for other_rel, other_txt in all_texts.items():
                if other_rel == rel:
                    continue
                if pat.search(other_txt):
                    if is_test_file(other_rel):
                        if other_rel.startswith(target_prefix):
                            same_dir_test_refs.append(other_rel)
                        else:
                            cross_dir_test_refs.append(other_rel)
                    else:
                        external_prod_refs += 1
            if external_prod_refs == 0:
                # Count internal references inside the same file (minus 1 for the declaration itself)
                internal_refs = max(0, len(pat.findall(text)) - 1)
                entry = {
                    "file": rel,
                    "symbol": sym,
                    "prod_refs": 0,
                    "internal_refs": internal_refs,
                    "same_dir_test_refs": same_dir_test_refs,
                    "cross_dir_test_refs": cross_dir_test_refs,
                    "is_wire_types_file": is_wire_types,
                    "role": "live_internal_helper" if internal_refs > 0 else "test_only_legacy_wrapper",
                }
                # Pure 0-ref symbols (0 prod, 0 test) are dead even inside types.ts!
                total_test_refs = len(same_dir_test_refs) + len(cross_dir_test_refs)
                if total_test_refs == 0 and internal_refs == 0:
                    entry["role"] = "completely_unused_dead_symbol"
                    dead_internal_candidates.append(entry)
                elif len(cross_dir_test_refs) == 0 and not is_wire_types:
                    dead_internal_candidates.append(entry)
                else:
                    test_only_cross_module_exports.append(entry)

    cycles = [c for c in tarjan_scc(graph) if any(x.startswith(target_prefix) for x in c)]

    # Test file summary
    test_summary = []
    for tr in target_tests:
        txt = all_texts[tr]
        case_count = len(re.findall(r"^\s*(?:it|test)\s*\(|^\s*def\s+test_", txt, re.M))
        test_summary.append({"file": tr, "loc": len(txt.splitlines()), "cases": case_count})

    report = {
        "target": args.target,
        "scope": scope_dir.relative_to(repo_root).as_posix(),
        "prod_files": len(target_prod),
        "prod_total_loc": sum(len(all_texts[r].splitlines()) for r in target_prod),
        "test_files": len(target_tests),
        "test_total_loc": sum(len(all_texts[r].splitlines()) for r in target_tests),
        "orphans": orphans,
        "same_zone_passthrough_candidates": passthrough_candidates,
        "hub_nodes": hubs,
        "cycles": cycles,
        "dead_internal_candidates": dead_internal_candidates,
        "test_only_cross_module_exports": test_only_cross_module_exports,
        "test_summary": test_summary,
    }

    out = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(out, encoding="utf-8")
    print(out)
    return 0


def cmd_blame_fence(args: argparse.Namespace) -> int:
    repo_root = Path(args.root).resolve()
    cmd = ["git", "log", "-L", f"{args.start},{args.end}:{args.file}", "-n", str(args.limit), "--no-patch", "--format=%h %ad %an | %s", "--date=short"]
    res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=False)
    print(res.stdout.strip() or res.stderr.strip() or "(no git history found)")
    return 0


def cmd_cochange(args: argparse.Namespace) -> int:
    repo_root = Path(args.root).resolve()
    cmd = ["git", "log", f"-n{args.commits}", "--name-only", "--pretty=format:---COMMIT---", "--", args.target]
    res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=False)
    pair_counts: Counter[tuple[str, str]] = Counter()
    file_counts: Counter[str] = Counter()

    blocks = res.stdout.split("---COMMIT---")
    for b in blocks:
        files = sorted({line.strip() for line in b.splitlines() if line.strip() and not is_test_file(line.strip())})
        if len(files) > 15:  # skip massive mechanical commits
            continue
        for f in files:
            file_counts[f] += 1
        for i in range(len(files)):
            for j in range(i + 1, len(files)):
                pair_counts[(files[i], files[j])] += 1

    report = {
        "target": args.target,
        "commits_scanned": args.commits,
        "hotspot_files": [{"file": f, "touches": c} for f, c in file_counts.most_common(10)],
        "top_cochange_pairs": [
            {"a": a, "b": b, "cochanges": c} for (a, b), c in pair_counts.most_common(10) if c >= 2
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Agent-executable diagnosis toolkit for codebase-slim")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_top = sub.add_parser("topology", help="Colored module dependency graph scan")
    p_top.add_argument("--root", default=".")
    p_top.add_argument("--target", required=True, help="Target module directory")
    p_top.add_argument("--scope", default=None, help="Wider scan scope for incoming references (e.g. web/src)")
    p_top.add_argument("--out", default=None)
    p_top.set_defaults(func=cmd_topology)

    p_bf = sub.add_parser("blame-fence", help="Chesterton's Fence git history lookup")
    p_bf.add_argument("--root", default=".")
    p_bf.add_argument("--file", required=True)
    p_bf.add_argument("--start", type=int, required=True)
    p_bf.add_argument("--end", type=int, required=True)
    p_bf.add_argument("--limit", type=int, default=5)
    p_bf.set_defaults(func=cmd_blame_fence)

    p_cc = sub.add_parser("cochange", help="Git co-change coupling analysis")
    p_cc.add_argument("--root", default=".")
    p_cc.add_argument("--target", required=True)
    p_cc.add_argument("--commits", type=int, default=80)
    p_cc.set_defaults(func=cmd_cochange)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
