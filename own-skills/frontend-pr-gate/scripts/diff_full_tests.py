#!/usr/bin/env python3
"""Deterministic Full Jest Suite Diff Gate (PR vs Base Branch).

Runs full test suite on current HEAD and compares failing suite set against a cached
or freshly computed base-branch JSON report. Blocks if ANY new test suite fails,
even when the repo has pre-existing unrelated test failures.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def run_tests(repo: Path, test_cmd: str, out_json: Path, runner: str):
    if runner == "auto":
        has_vitest = any((repo / f).is_file() for f in ("vitest.config.ts", "vitest.config.js", "vitest.config.mts"))
        runner = "vitest" if has_vitest else "jest"
    if runner == "vitest":
        cmd = f"{test_cmd} --reporter=json --outputFile={out_json}"
    else:
        cmd = f"{test_cmd} --json --outputFile={out_json}"
    subprocess.run(cmd, cwd=str(repo), shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not out_json.is_file():
        raise RuntimeError(f"Test command did not emit JSON report at {out_json}: {cmd}")
    return json.loads(out_json.read_text(encoding="utf-8"))


def failed_suites(report: dict, repo: Path) -> dict[str, str]:
    prefix = str(repo.resolve()).rstrip("/") + "/"
    res = {}
    for tr in report.get("testResults", []):
        if tr.get("status") == "failed":
            name = tr["name"].replace(prefix, "")
            # Normalize absolute worktree paths (e.g. /tmp/master_worktree/test/...) to repo-relative paths.
            for anchor in ("/test/", "/src/", "/tests/"):
                if anchor in name:
                    name = name[name.index(anchor) + 1:]
                    break
            lines = [l.strip() for l in (tr.get("message") or "").splitlines() if l.strip()]
            summary = next((l for l in lines if any(k in l for k in ("Error", "Expected", "Cannot", "Missing"))), lines[0] if lines else "")
            res[name] = summary[:160]
    return res


def main():
    ap = argparse.ArgumentParser(description="Diff full Jest suite failures between base and HEAD.")
    ap.add_argument("--repo", default=".", help="Git repo path")
    ap.add_argument("--base-json", required=True, help="Path to base branch Jest JSON report (will generate if --generate-base is set)")
    ap.add_argument("--head-json", default="/tmp/head_jest_gate.json", help="Output path for HEAD Jest JSON report")
    ap.add_argument("--test-cmd", default="", help="Test command (defaults to vitest run or react-app-rewired test)")
    ap.add_argument("--runner", choices=["auto", "vitest", "jest"], default="auto", help="Test runner JSON flag style")
    ap.add_argument("--reuse-head", action="store_true", help="Reuse existing --head-json without re-running tests")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    base_path = Path(args.base_json)
    head_path = Path(args.head_json)

    runner = args.runner
    if runner == "auto":
        has_vitest = any((repo / f).is_file() for f in ("vitest.config.ts", "vitest.config.js", "vitest.config.mts"))
        runner = "vitest" if has_vitest else "jest"
    test_cmd = args.test_cmd or ("npx vitest run" if runner == "vitest" else "CI=true npx react-app-rewired test --watchAll=false")

    if not base_path.is_file():
        print(f"ERROR: Base test report not found at {base_path}. Generate it on origin/main first.", file=sys.stderr)
        sys.exit(2)

    base_report = json.loads(base_path.read_text(encoding="utf-8"))
    head_report = json.loads(head_path.read_text(encoding="utf-8")) if (args.reuse_head and head_path.is_file()) else run_tests(repo, test_cmd, head_path, runner)

    base_fails = failed_suites(base_report, repo)
    head_fails = failed_suites(head_report, repo)

    new_fails = sorted(set(head_fails) - set(base_fails))
    fixed = sorted(set(base_fails) - set(head_fails))

    out = {
        "ok": len(new_fails) == 0,
        "base_passed": base_report.get("numPassedTestSuites", 0),
        "base_failed": base_report.get("numFailedTestSuites", 0),
        "head_passed": head_report.get("numPassedTestSuites", 0),
        "head_failed": head_report.get("numFailedTestSuites", 0),
        "new_failures": [{"suite": s, "error": head_fails[s]} for s in new_fails],
        "fixed_suites": fixed,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
