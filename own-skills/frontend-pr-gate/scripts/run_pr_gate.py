#!/usr/bin/env python3
"""L1 Deterministic Frontend PR Hard-Gate Runner.

Runs fast, deterministic static checks on `git diff <base>..HEAD` (zero LLM cost):
  1. PR Scope & Atomicity check (warns when >15 non-test code files changed)
  2. L0 Code Hygiene on ADDED lines (control-flow nesting depth <=3, no added console.log)
  3. Async Resilience check (React.lazy -> ErrorBoundary, dynamic import -> .catch, setTimeout -> clearTimeout)
  4. Deleted-Import Transitive Side-Effect Scanner (axios.defaults, interceptors, setDefault, registerPlugin, window./prototype.)
  5. Asset Replacement Residual Scanner (if .webp replaces .png/.gif, checks codebase for leftover same-stem .png/.gif)
  6. Progressive Postmortem Matcher (surfaces ONLY Top-K matching historical cases)
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from match_postmortems import match_cases

SIDE_EFFECT_RE = re.compile(
    r"(axios\.defaults\.|interceptors\.(request|response)\.use|"
    r"\.setDefault\(|registerPlugin\(|Object\.defineProperty\(\s*window|"
    r"\bwindow\.[A-Za-z_$][\w$]*\s*=|\bglobalThis\.[A-Za-z_$][\w$]*\s*=|"
    r"\.prototype\.[A-Za-z_$][\w$]*\s*=)"
)

CODE_EXTS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
STYLE_EXTS = {".css", ".less", ".scss", ".html"}


def git_out(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        text=True,
        errors="replace",
        stderr=subprocess.DEVNULL,
    )


def read_ref_file(repo: Path, ref: str, rel_path: str) -> str | None:
    try:
        return git_out(repo, "show", f"{ref}:{rel_path}")
    except subprocess.CalledProcessError:
        return None


def resolve_local_import(repo: Path, ref: str, importer: str, spec: str) -> str | None:
    if spec.startswith("@/"):
        raw_parts = ("src", *spec[2:].split("/"))
    elif spec.startswith("."):
        parent = Path(importer).parent
        raw_parts = (*parent.parts, *spec.split("/"))
    else:
        return None

    parts = []
    for p in raw_parts:
        if not p or p == ".":
            continue
        if p == "..":
            if parts:
                parts.pop()
        else:
            parts.append(p)
    if not parts:
        return None
    base = "/".join(parts)

    candidates = [
        *( [base] if Path(base).suffix else [] ),
        *(f"{base}{ext}" for ext in (".ts", ".tsx", ".js", ".jsx")),
        *(f"{base}/index{ext}" for ext in (".ts", ".tsx", ".js", ".jsx")),
    ]
    for c in candidates:
        if read_ref_file(repo, ref, c) is not None:
            return c
    return None


def scan_transitive_side_effects(repo: Path, base_ref: str, start_file: str, max_depth: int = 4):
    visited = set()
    queue = [(start_file, 0)]
    hits = []
    while queue:
        cur, depth = queue.pop(0)
        if cur in visited or depth > max_depth:
            continue
        visited.add(cur)
        content = read_ref_file(repo, base_ref, cur)
        if not content:
            continue
        for idx, line in enumerate(content.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("//") or stripped.startswith("*"):
                continue
            m = SIDE_EFFECT_RE.search(stripped)
            if m:
                hits.append({"file": cur, "line": idx, "code": stripped[:110], "pattern": m.group(0)})
        if depth < max_depth:
            for spec in re.findall(r"""(?:from|import)\s+['"]([^'"]+)['"]""", content):
                resolved = resolve_local_import(repo, base_ref, cur, spec)
                if resolved and resolved not in visited:
                    queue.append((resolved, depth + 1))
    return hits


def check_added_nesting(added_lines: list[tuple[int, str]], max_depth: int = 3):
    """Detect deep control-flow nesting (> max_depth) inside contiguous added code blocks."""
    warnings = []
    ctrl_stack: list[int] = []  # indentation levels of active control-flow blocks
    prev_ln = -999
    ctrl_re = re.compile(r"^(if|else\s+if|for|while|switch|try|catch)\b")

    for lineno, line in added_lines:
        if lineno > prev_ln + 1:
            ctrl_stack.clear()
        prev_ln = lineno

        s = line.strip()
        if not s or s.startswith("//") or s.startswith("*"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        # Pop blocks whose indentation is >= current line
        while ctrl_stack and indent <= ctrl_stack[-1]:
            ctrl_stack.pop()
        if ctrl_re.match(s) and s.endswith("{"):
            ctrl_stack.append(indent)
            if len(ctrl_stack) > max_depth:
                warnings.append({"line": lineno, "depth": len(ctrl_stack), "code": s[:100]})
    return warnings


def parse_diff_by_file(diff_text: str):
    files = {}
    cur = None
    lineno = 0
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            m = re.search(r" b/(.+)$", raw)
            cur = m.group(1) if m else None
            if cur:
                files[cur] = {"added": [], "removed": []}
        elif raw.startswith("@@ ") and cur:
            m = re.search(r"\+(\d+)", raw)
            lineno = int(m.group(1)) if m else 0
        elif cur and raw.startswith("+") and not raw.startswith("+++"):
            files[cur]["added"].append((lineno, raw[1:]))
            lineno += 1
        elif cur and raw.startswith("-") and not raw.startswith("---"):
            files[cur]["removed"].append(raw[1:])
        elif cur and not raw.startswith("\\"):
            lineno += 1
    return files


def run_gates(repo: Path, base: str, head: str, max_code_files: int, run_repo_checks: bool = False):
    changed_files = [f for f in git_out(repo, "diff", "--name-only", f"{base}..{head}").splitlines() if f]
    diff_text = git_out(
        repo, "diff", "-U3", f"{base}..{head}", "--", ".",
        ":!*.svg", ":!*.webp", ":!*.png", ":!*.gif", ":!*.lock", ":!package-lock.json"
    )
    by_file = parse_diff_by_file(diff_text)

    # Check if an ErrorBoundary exists in layout/router shell at HEAD
    shell_has_eb = False
    for shell_candidate in ("src/router/MainLayout.tsx", "src/router/index.tsx", "src/App.tsx"):
        sc = read_ref_file(repo, head, shell_candidate) or ""
        if "ErrorBoundary" in sc:
            shell_has_eb = True

    all_added_by_file = {f: "\n".join(l for _, l in h["added"]) for f, h in by_file.items()}
    all_added_combined = "\n".join(all_added_by_file.values())

    errors = []
    warnings = []

    # 1. PR Scope Atomicity
    code_files = [f for f in changed_files if Path(f).suffix in CODE_EXTS and ".test." not in f]
    if len(code_files) > max_code_files:
        warnings.append({
            "gate": "G1_PR_SCOPE",
            "message": f"Changed {len(code_files)} non-test code files (recommended <= {max_code_files} for atomic low-risk PRs).",
            "files": code_files,
        })

    # 2, 3, 4, 5 per-file checks
    replaced_assets = set()
    reported_se_pairs = set()

    for f, hunks in by_file.items():
        ext = Path(f).suffix
        is_test = ".test." in f or ".spec." in f
        added_text = all_added_by_file[f]
        head_content = read_ref_file(repo, head, f) or ""

        if ext in CODE_EXTS and not is_test:
            # 2a. Deep control-flow nesting (>3) in added lines
            deep = check_added_nesting(hunks["added"], max_depth=3)
            if deep:
                warnings.append({
                    "gate": "G2_NESTING_DEPTH",
                    "file": f,
                    "message": f"Added control-flow exceeds nesting depth 3 ({len(deep)} spot(s)); flatten with early returns/helpers.",
                    "samples": deep[:3],
                })

            # 2b. console.log left in added lines
            for ln, line in hunks["added"]:
                if re.search(r"\bconsole\.log\s*\(", line) and not line.strip().startswith("//"):
                    warnings.append({
                        "gate": "G2_CONSOLE_LOG",
                        "file": f,
                        "line": ln,
                        "message": "Added console.log statement; remove debug logging before PR.",
                    })

            # 3a. Newly added React.lazy without ErrorBoundary
            # Only route-table files (src/router/index.*) may inherit shell ErrorBoundary;
            # layout chrome widgets (Sider, Header, Footer, BottomNav) MUST have a local ErrorBoundary
            # so a non-core widget 503 never triggers full-page reload or wipes active forms (PM-018).
            if re.search(r"\blazy\s*\(", added_text):
                has_local_eb = "ErrorBoundary" in head_content
                is_router_table = bool(re.match(r"^src/router/index\.(ts|tsx|js|jsx)$", f)) and shell_has_eb
                if not has_local_eb and not is_router_table:
                    errors.append({
                        "gate": "G3_LAZY_NO_ERROR_BOUNDARY",
                        "file": f,
                        "message": "Added React.lazy() without a local ErrorBoundary in the same file (risk: ChunkLoadError white-screen or non-core widget crashing parent page).",
                    })

            # 3d. Dynamic import() placed AFTER irreversible on-chain/user side-effect calls (PM-017)
            if re.search(r"\bawait\s+import\s*\(", added_text):
                lines = head_content.splitlines()
                side_effect_re = re.compile(
                    r"\b(ensurePermit2Approval|preparePermit2|buildPermit2Permits|approveERC20|approveToken|signTypedData|signMessage|sendTransaction)\b"
                )
                for idx, line in enumerate(lines):
                    if re.search(r"\bawait\s+import\s*\(", line) and not line.strip().startswith("//"):
                        window_before = "\n".join(lines[max(0, idx - 35):idx])
                        m_se = side_effect_re.search(window_before)
                        if m_se:
                            errors.append({
                                "gate": "G6_LAZY_IMPORT_AFTER_SIDE_EFFECT",
                                "file": f,
                                "message": f"Dynamic await import() at L{idx + 1} appears after irreversible call '{m_se.group(1)}'; preload SDK chunk BEFORE approval/signing (PM-017).",
                            })
                            break

            # 3e. i18n.changeLanguage inside catch block without request-sequence race guard (PM-020)
            if re.search(r"\bi18n\.changeLanguage\s*\(", added_text) and "catch" in added_text:
                if not re.search(r"(languageRequest|requestId|requestSeq|requestBefore|seq\s*!==|token\s*!==)", head_content):
                    warnings.append({
                        "gate": "G7_I18N_FALLBACK_RACE",
                        "file": f,
                        "message": "Calls i18n.changeLanguage() in error/fallback path without a monotonic request sequence guard (risk: stale fallback overwriting newer user locale switch, PM-020).",
                    })

            # 3b. Newly added dynamic import().then( without .catch(
            if re.search(r"\bimport\s*\([^)]+\)\s*(?:\n\s*)?\.then\s*\(", added_text) and ".catch(" not in head_content:
                errors.append({
                    "gate": "G3_DYNAMIC_IMPORT_NO_CATCH",
                    "file": f,
                    "message": "Added dynamic import().then(...) without .catch() fallback handler.",
                })

            # 3c. Newly added setTimeout without clearTimeout in same file
            if re.search(r"\bsetTimeout\s*\(", added_text) and "clearTimeout" not in head_content:
                warnings.append({
                    "gate": "G3_SETTIMEOUT_NO_CLEANUP",
                    "file": f,
                    "message": "Added setTimeout() without clearTimeout() cleanup in module (risk: rapid re-click race or post-unmount setState).",
                })

            # 4. Deleted static imports -> scan transitive top-level side effects!
            for rem in hunks["removed"]:
                m_imp = re.search(r"""^\s*import\s+(?:.+?\s+from\s+)?['"]([^'"]+)['"]""", rem)
                if not m_imp:
                    continue
                spec = m_imp.group(1)
                if spec in head_content:
                    continue
                resolved = resolve_local_import(repo, base, f, spec)
                if not resolved:
                    continue
                se_hits = scan_transitive_side_effects(repo, base, resolved, max_depth=4)
                if not se_hits:
                    continue
                se_files = sorted({h["file"] for h in se_hits})
                # Filter out side-effect files explicitly re-imported at app entry in this PR
                unaccounted = []
                for h in se_hits:
                    sf = h["file"]
                    stem = re.sub(r"(\/index)?\.(ts|tsx|js|jsx)$", "", sf.replace("src/", ""))
                    entry_reimported = bool(
                        re.search(rf"""import\s+['"](?:\./|@/){re.escape(stem)}['"]""", all_added_combined)
                    )
                    if not entry_reimported:
                        unaccounted.append(h)
                key = (f, spec, tuple(sorted({h["file"] for h in unaccounted})))
                if unaccounted and key not in reported_se_pairs:
                    reported_se_pairs.add(key)
                    warnings.append({
                        "gate": "G4_DELETED_IMPORT_SIDE_EFFECT",
                        "file": f,
                        "removed_import": spec,
                        "resolved": resolved,
                        "message": "Removed static import whose dependency chain executes top-level side effects! Verify they still run on boot.",
                        "side_effects": unaccounted[:4],
                    })

        # 5. Track replaced .png/.gif -> .webp assets
        if ext in (CODE_EXTS | STYLE_EXTS):
            rem_assets = set(re.findall(r"([A-Za-z0-9_./-]+)\.(png|gif)\b", "\n".join(hunks["removed"])))
            add_webps = set(re.findall(r"([A-Za-z0-9_./-]+)\.webp\b", added_text))
            for stem, old_ext in rem_assets:
                norm_stem = stem.split("public/")[-1].lstrip("./")
                if any(a.endswith(norm_stem) or norm_stem.endswith(a.split("public/")[-1].lstrip("./")) for a in add_webps):
                    if "<picture>" not in head_content:
                        replaced_assets.add((norm_stem, old_ext))

    # Scan HEAD files for leftover replaced asset references
    for norm_stem, old_ext in sorted(replaced_assets):
        target = f"{norm_stem}.{old_ext}"
        try:
            grep_out = git_out(repo, "grep", "-n", target, head, "--", "src/", "public/index.html")
            leftovers = [l for l in grep_out.splitlines() if "<picture>" not in l]
            if leftovers:
                errors.append({
                    "gate": "G5_REPLACED_ASSET_RESIDUAL",
                    "asset": target,
                    "message": f"Replaced {target} with .webp, but leftover reference(s) remain in codebase (risk: duplicate download).",
                    "leftovers": leftovers[:5],
                })
        except subprocess.CalledProcessError:
            pass

    # 5b. Auto-detect & run repo package.json check:* scripts (e.g. check:i18n) when enabled
    if run_repo_checks:
        pkg_path = repo / "package.json"
        if pkg_path.is_file():
            try:
                pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
                scripts = pkg.get("scripts") or {}
                check_scripts = sorted(k for k in scripts if k.startswith("check:"))
                env = os.environ.copy()
                # Also surface bundled ripgrep if rg is not on default PATH
                if not shutil.which("rg", path=env.get("PATH", "")):
                    for candidate in (
                        "/opt/homebrew/bin",
                        "/usr/local/bin",
                    ):
                        if (Path(candidate) / "rg").is_file():
                            env["PATH"] = f"{candidate}:{env.get('PATH', '')}"
                            break
                for script_name in check_scripts:
                    proc = subprocess.run(
                        ["npm", "run", script_name],
                        cwd=str(repo),
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=120,
                    )
                    if proc.returncode != 0:
                        tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-8:]
                        errors.append({
                            "gate": "G8_REPO_CHECK_FAILED",
                            "file": f"npm run {script_name}",
                            "message": f"Repo script 'npm run {script_name}' failed (exit {proc.returncode}); never skip missing CLI or check:* failures.",
                            "leftovers": tail,
                        })
            except Exception as exc:
                errors.append({
                    "gate": "G8_REPO_CHECK_FAILED",
                    "file": "package.json",
                    "message": f"Failed to execute repo check:* scripts: {exc}",
                })

    # 6. Progressive Postmortem Match
    matched_postmortems = match_cases(repo, base, head, [], top_k=5)

    return {
        "ok": len(errors) == 0,
        "base": base,
        "head": head,
        "changed_files_total": len(changed_files),
        "changed_code_files": len(code_files),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "matched_postmortems": matched_postmortems,
    }


def main():
    ap = argparse.ArgumentParser(description="Run L1 deterministic hard gates + progressive postmortem match.")
    ap.add_argument("--repo", default=".", help="Git repository path")
    ap.add_argument("--base", default="origin/main", help="Base ref")
    ap.add_argument("--head", default="HEAD", help="Head ref")
    ap.add_argument("--max-code-files", type=int, default=15, help="Soft limit for atomic PR code files")
    ap.add_argument("--run-repo-checks", action="store_true", help="Also execute package.json check:* scripts (e.g. check:i18n) as hard gates")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    args = ap.parse_args()

    res = run_gates(Path(args.repo).resolve(), args.base, args.head, args.max_code_files, run_repo_checks=args.run_repo_checks)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        status = "PASS" if res["ok"] else "BLOCKED"
        print(f"L1 PR GATE: {status} | files={res['changed_files_total']} (code={res['changed_code_files']}) | errors={res['error_count']} | warnings={res['warning_count']}")
        if res["errors"]:
            print("\n=== ERRORS (MUST FIX BEFORE MERGE) ===")
            for e in res["errors"]:
                print(f"  [ERROR] {e['gate']} ({e.get('file') or e.get('asset')}): {e['message']}")
                for lo in e.get("leftovers", []):
                    print(f"      -> {lo}")
        if res["warnings"]:
            print("\n=== WARNINGS (REVIEW / VERIFY) ===")
            for w in res["warnings"]:
                loc = w.get("file") or "PR"
                print(f"  [WARN]  {w['gate']} ({loc}): {w['message']}")
                for se in w.get("side_effects", []):
                    print(f"      -> {se['file']}:{se['line']}  {se['code']}")
                for sp in w.get("samples", []):
                    print(f"      -> L{sp['line']} (depth={sp['depth']}): {sp['code']}")
        if res["matched_postmortems"]:
            print("\n=== MATCHED HISTORICAL POSTMORTEMS (Top-K Progressive Recall) ===")
            for pm in res["matched_postmortems"]:
                print(f"  [{pm['severity']}] {pm['id']} ({pm['domain']}): {pm['one_liner']}")
                print(f"      doc: {pm['doc_path']}")
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
