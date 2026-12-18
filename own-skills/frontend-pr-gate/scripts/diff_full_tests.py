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


def run_jest(repo: Path, test_cmd: str, out_json: Path):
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
            lines = [l.strip() for l in (tr.get("message") or "").splitlines() if l.strip()]
            summary = next((l for l in lines if any(k in l for k in ("Error", "Expected", "Cannot", "Missing"))), lines[0] if lines else "")
            res[name] = summary[:160]
    return res


def main():
    ap = argparse.ArgumentParser(description="Diff full Jest suite failures between base and HEAD.")
    ap.add_argument("--repo", default=".", help="Git repo path")
    ap.add_argument("--base-json", required=True, help="Path to base branch Jest JSON report (will generate if --generate-base is set)")
    ap.add_argument("--head-json", default="/tmp/head_jest_gate.json", help="Output path for HEAD Jest JSON report")
    ap.add_argument("--test-cmd", default="CI=true npx react-app-rewired test --watchAll=false", help="Jest command")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    base_path = Path(args.base_json)
    head_path = Path(args.head_json)

    if not base_path.is_file():
        print(f"ERROR: Base Jest report not found at {base_path}. Generate it on origin/main first.", file=sys.stderr)
        sys.exit(2)

    base_report = json.loads(base_path.read_text(encoding="utf-8"))
    head_report = run_jest(repo, args.test_cmd, head_path)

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
