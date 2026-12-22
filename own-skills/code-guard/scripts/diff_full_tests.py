#!/usr/bin/env python3
"""Deterministic Full Test-Suite Diff Gate (PR vs Base Branch, Python 3.9+ stdlib only).

Features:
- Auto-detects Vitest / Jest (respecting custom package.json scripts.test flags) and package manager
- Graceful SKIPPED_NO_TEST_RUNNER structured output when repo has no Vitest/Jest configured
- Real --generate-base via isolated temporary git worktree with Monorepo-safe workspace symlink redirection
  (prevents base worktree from reading HEAD dirty workspace packages) and clean single-commit diagnostics
- Seals 0-test empty report false-greens (`EMPTY_TEST_REPORT`, non-zero exit unless `--allow-empty`)
- Seals suite load crash masking (`NEW_SUITE_LOAD_CRASH` when a suite with base assertions crashes with `assertionResults: []`)
- Detects test-count / passed-count shrinkage and `.skip` spikes (warns on moderate drop, blocks on >50% vanish unless `--allow-shrinkage`; `.skip()` regressions require independent `--allow-skipped`)
- Dual-layer diff: assertion-level (`relativePath :: fullName`) + suite-level (`relativePath`)
- Monorepo-safe repo-relative path normalization
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

COMPOUND_SHELL_OP_RE = re.compile(r"&&|\|\||[;|]")
DEFAULT_TEST_TIMEOUT = 180

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from _lib.git_env import (
    EMPTY_TREE_SHA,
    _find_workspace_package_jsons,
    _resolve_file_package_dir,
    build_node_env,
    collect_diff_context,
    find_touched_shared_packages,
    git_ref_sha,
    git_run,
    is_internal_gate_path,
    is_lockfile_path,
    resolve_base_ref,
    resolve_js_bin,
)
from detect_stack import detect_repo_stack


class StructuredGateError(RuntimeError):
    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status = status


class EmptyTestReportError(StructuredGateError):
    def __init__(self, message: str) -> None:
        super().__init__("EMPTY_TEST_REPORT", message)


class RunnerCrashError(StructuredGateError):
    def __init__(self, message: str) -> None:
        super().__init__("RUNNER_EXECUTION_FAILED", message)


class RunnerTimeoutError(StructuredGateError):
    def __init__(self, message: str) -> None:
        super().__init__("RUNNER_TIMEOUT", message)


def _validate_report_json(
    path: Path,
    cmd: str,
    stderr_tail: str = "",
    *,
    allow_empty: bool = False,
    runner_rc: Optional[int] = None,
) -> Dict[str, object]:
    if not path.is_file():
        raise RunnerCrashError(
            f"Test runner did not emit JSON report at {path}.\nCommand: {cmd}\nStderr tail:\n{stderr_tail}"
        )
    if path.stat().st_size == 0:
        raise RunnerCrashError(
            f"Test runner wrote empty JSON report at {path}.\nCommand: {cmd}\nStderr tail:\n{stderr_tail}"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RunnerCrashError(
            f"Test runner emitted invalid JSON at {path}: {exc}\nCommand: {cmd}\nStderr tail:\n{stderr_tail}"
        )
    if not isinstance(data, dict) or not isinstance(data.get("testResults"), list):
        raise RunnerCrashError(
            f"JSON report at {path} missing 'testResults' list.\nCommand: {cmd}\nStderr tail:\n{stderr_tail}"
        )

    test_results = data["testResults"]
    has_failed_suite = any(
        isinstance(tr, dict) and str(tr.get("status", "")).lower() == "failed"
        for tr in test_results
    )
    counted_assertions = sum(
        len(tr.get("assertionResults") or [])
        for tr in test_results
        if isinstance(tr, dict) and isinstance(tr.get("assertionResults"), list)
    )
    raw_total = data.get("numTotalTests")
    reported_total = int(raw_total) if isinstance(raw_total, int) else counted_assertions
    effective_total = max(reported_total, counted_assertions)

    is_synthetic_empty_base = bool(data.get("_pr_gate_missing_base_pkgs")) and len(test_results) == 0
    if not allow_empty and not is_synthetic_empty_base:
        if len(test_results) == 0:
            raise EmptyTestReportError(
                f"EMPTY_TEST_REPORT: JSON report at {path} contains 0 test suites (testResults: []). "
                "Verify test runner config/filters or pass --allow-empty if intentional."
            )
        if effective_total == 0 and not has_failed_suite:
            raise EmptyTestReportError(
                f"EMPTY_TEST_REPORT: JSON report at {path} executed 0 test assertions (numTotalTests=0) "
                "with no failed suites. Verify test discovery or pass --allow-empty if intentional."
            )

    if runner_rc is not None and runner_rc != 0:
        has_any_failure = (
            has_failed_suite
            or int(data.get("numFailedTestSuites") or 0) > 0
            or int(data.get("numFailedTests") or 0) > 0
            or data.get("success") is False
        )
        if not has_any_failure:
            raise RunnerCrashError(
                f"Test runner exited with code {runner_rc} while JSON report recorded 0 failures.\n"
                f"Command: {cmd}\nStderr tail:\n{stderr_tail}"
            )

    return data


def _build_runner_cmd(
    base_cmd: str,
    runner: str,
    out_json: Path,
    *,
    allow_empty: bool = False,
) -> str:
    quoted = f'"{out_json}"'
    pass_empty_flag = ""
    if allow_empty and not re.search(r"--passWithNoTests\b", base_cmd, re.IGNORECASE):
        pass_empty_flag = " --passWithNoTests"
    if runner == "vitest":
        return f"{base_cmd}{pass_empty_flag} --reporter=json --outputFile={quoted}"
    return f"{base_cmd}{pass_empty_flag} --json --outputFile={quoted}"


def _make_runner_env(cwd: Path, root_dir: Path) -> Dict[str, str]:
    extra_bins = [cwd / "node_modules" / ".bin"]
    return build_node_env(root_dir, extra_bin_dirs=extra_bins)


def _rewrite_cmd_with_resolved_bin(
    base_cmd: str,
    cwd: Path,
    root_dir: Path,
    env: Dict[str, str],
) -> str:
    """Prefer local <pkg|root>/node_modules/.bin/<vitest|jest> directly (worktree-safe, non-login-shell safe)."""
    stripped = base_cmd.strip()
    prefix_env = ""
    rest = stripped
    m_env = re.match(r"^((?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)+)(.+)$", rest)
    if m_env:
        prefix_env = m_env.group(1)
        rest = m_env.group(2).strip()

    for tool in ("vitest", "jest"):
        # Match bare `vitest ...` or `<npx|pnpm exec|yarn|bunx> vitest ...`
        m_tool = re.match(
            rf"^(?:(?:npx|pnpm\s+exec|yarn|bunx)\s+)?{tool}(?=\s|$)(.*)$",
            rest,
        )
        if m_tool:
            local_bin = resolve_js_bin(tool, cwd, root_dir, env)
            if local_bin:
                # Prefer direct binary execution whenever local node_modules/.bin/<tool> or PATH binary is found
                return f"{prefix_env}{shlex.quote(local_bin)}{m_tool.group(1)}"
    return base_cmd


def run_tests(
    cwd: Path,
    test_cmd: str,
    out_json: Path,
    runner: str,
    *,
    root_dir: Optional[Path] = None,
    allow_empty: bool = False,
    timeout: int = DEFAULT_TEST_TIMEOUT,
) -> Dict[str, object]:
    """Run full tests into a fresh out_json; unlinks stale file first, enforces timeout & non-interactive stdin."""
    out_json.parent.mkdir(parents=True, exist_ok=True)
    if out_json.exists():
        try:
            out_json.unlink()
        except OSError as exc:
            raise RunnerCrashError(f"Could not clear stale report {out_json} before test run: {exc}")

    effective_root = (root_dir or cwd).resolve()
    env = _make_runner_env(cwd, effective_root)
    resolved_base_cmd = _rewrite_cmd_with_resolved_bin(test_cmd, cwd, effective_root, env)
    cmd = _build_runner_cmd(resolved_base_cmd, runner, out_json, allow_empty=allow_empty)

    popen_kwargs: Dict[str, object] = {
        "cwd": str(cwd),
        "env": env,
        "shell": True,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "errors": "replace",
    }
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True

    tmp_out = out_json.with_suffix(out_json.suffix + ".tmp")
    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
        try:
            stdout_s, stderr_s = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name != "nt":
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    proc.kill()
            else:
                proc.kill()
            try:
                stdout_s, stderr_s = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                if os.name != "nt":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        proc.kill()
                else:
                    proc.kill()
                stdout_s, stderr_s = proc.communicate()
            tail_lines = ((stderr_s or "") + "\n" + (stdout_s or "")).strip().splitlines()[-12:]
            tail = "\n".join(tail_lines)
            raise RunnerTimeoutError(
                f"Test runner timed out after {timeout}s.\nCommand: {cmd}\nOutput tail:\n{tail}"
            )

        stderr_lines = ((stderr_s or "") + "\n" + (stdout_s or "")).strip().splitlines()[-12:]
        stderr_tail = "\n".join(stderr_lines)

        report = _validate_report_json(
            out_json,
            cmd,
            stderr_tail=stderr_tail,
            allow_empty=allow_empty,
            runner_rc=proc.returncode,
        )
        # Record the repository/worktree root so paths normalize cleanly across monorepos & worktrees
        report["_pr_gate_root"] = str(effective_root)
        tmp_out.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        os.replace(str(tmp_out), str(out_json))
        return report
    except Exception:
        # Never leave behind a poisoned report or base cache file on runner crash / timeout / validation failure
        for artifact in (out_json, tmp_out):
            if artifact.exists():
                try:
                    artifact.unlink()
                except OSError:
                    pass
        raise


def _run_targets_merged(
    work_root: Path,
    targets: Sequence[Tuple[str, str, str]],
    out_json: Path,
    *,
    allow_empty: bool = False,
    timeout: int = DEFAULT_TEST_TIMEOUT,
) -> Dict[str, object]:
    """Run tests across 1 or more target packages under `work_root` and merge into one JSON report."""
    if len(targets) == 1:
        pkg_rel, runner, test_cmd = targets[0]
        pkg_cwd = work_root if pkg_rel == "." else (work_root / pkg_rel)
        if not pkg_cwd.is_dir():
            raise StructuredGateError(
                "INVALID_PKG",
                f"Target package directory '{pkg_rel}' does not exist under '{work_root}'.",
            )
        return run_tests(pkg_cwd, test_cmd, out_json, runner, root_dir=work_root, allow_empty=allow_empty, timeout=timeout)

    if out_json.exists():
        try:
            out_json.unlink()
        except OSError as exc:
            raise RunnerCrashError(f"Could not clear stale report {out_json} before test run: {exc}")

    merged_results: List[object] = []
    num_passed_suites = 0
    num_failed_suites = 0
    num_total_tests = 0
    num_passed_tests = 0
    num_failed_tests = 0
    num_pending_tests = 0

    for idx, (pkg_rel, runner, test_cmd) in enumerate(targets):
        pkg_cwd = work_root if pkg_rel == "." else (work_root / pkg_rel)
        if not pkg_cwd.is_dir():
            continue
        sub_out = out_json.with_suffix(f".part{idx}.json")
        try:
            rep = run_tests(pkg_cwd, test_cmd, sub_out, runner, root_dir=work_root, allow_empty=allow_empty, timeout=timeout)
            merged_results.extend(rep.get("testResults", []))
            num_passed_suites += int(rep.get("numPassedTestSuites") or 0)
            num_failed_suites += int(rep.get("numFailedTestSuites") or 0)
            num_total_tests += int(rep.get("numTotalTests") or 0)
            num_passed_tests += int(rep.get("numPassedTests") or 0)
            num_failed_tests += int(rep.get("numFailedTests") or 0)
            num_pending_tests += int(rep.get("numPendingTests") or 0)
        finally:
            if sub_out.exists():
                try:
                    sub_out.unlink()
                except OSError:
                    pass

    merged: Dict[str, object] = {
        "success": num_failed_suites == 0 and num_failed_tests == 0,
        "numTotalTestSuites": len(merged_results),
        "numPassedTestSuites": num_passed_suites,
        "numFailedTestSuites": num_failed_suites,
        "numTotalTests": num_total_tests,
        "numPassedTests": num_passed_tests,
        "numFailedTests": num_failed_tests,
        "numPendingTests": num_pending_tests,
        "testResults": merged_results,
        "_pr_gate_root": str(work_root.resolve()),
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_json.with_suffix(out_json.suffix + ".tmp")
    try:
        tmp_out.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
        os.replace(str(tmp_out), str(out_json))
        return _validate_report_json(out_json, "merged-monorepo-tests", allow_empty=allow_empty)
    except Exception:
        for artifact in (out_json, tmp_out):
            if artifact.exists():
                try:
                    artifact.unlink()
                except OSError:
                    pass
        raise


def _normalize_rel_path(raw_name: str, root_dir: Optional[Path], repo: Path) -> str:
    norm = raw_name.replace("\\", "/")
    candidates: List[str] = []
    if root_dir is not None:
        candidates.append(str(root_dir.resolve()).replace("\\", "/").rstrip("/") + "/")
        candidates.append(str(root_dir).replace("\\", "/").rstrip("/") + "/")
    candidates.append(str(repo.resolve()).replace("\\", "/").rstrip("/") + "/")
    candidates.append(str(repo).replace("\\", "/").rstrip("/") + "/")

    for prefix in candidates:
        if norm.startswith(prefix):
            return norm[len(prefix):]
    m_wt = norm.find("pr_gate_base_wt_")
    if m_wt != -1:
        slash = norm.find("/", m_wt)
        if slash != -1:
            return norm[slash + 1:]
    return norm.lstrip("./")


def extract_report_details(
    report: Dict[str, object],
    repo: Path,
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, Dict[str, object]], Dict[str, int]]:
    """Extract suite-level failures, assertion-level failures, per-suite stats & aggregate test totals."""
    root_meta = report.get("_pr_gate_root")
    root_dir = Path(str(root_meta)) if isinstance(root_meta, str) and root_meta else None

    failed_suites: Dict[str, str] = {}
    failed_assertions: Dict[str, str] = {}
    suite_stats: Dict[str, Dict[str, object]] = {}

    counted_total_tests = 0
    counted_passed_tests = 0
    counted_failed_tests = 0
    counted_skipped_tests = 0
    counted_passed_suites = 0
    counted_failed_suites = 0

    for tr in report.get("testResults", []):
        if not isinstance(tr, dict):
            continue
        rel_name = _normalize_rel_path(str(tr.get("name", "")), root_dir, repo)
        suite_status = str(tr.get("status", "")).lower()

        assertions = tr.get("assertionResults")
        ar_list = assertions if isinstance(assertions, list) else []
        s_passed = 0
        s_failed = 0
        s_skipped = 0
        has_failed_assertion = False
        assertion_statuses: Dict[str, str] = {}

        for ar in ar_list:
            if not isinstance(ar, dict):
                continue
            counted_total_tests += 1
            ar_status = str(ar.get("status", "")).lower()
            full_title = str(ar.get("fullName") or ar.get("title") or "<unnamed>")
            prev_st = assertion_statuses.get(full_title)
            if prev_st != "failed":
                assertion_statuses[full_title] = ar_status
            if ar_status == "failed":
                s_failed += 1
                counted_failed_tests += 1
                has_failed_assertion = True
                msgs = ar.get("failureMessages")
                if isinstance(msgs, list) and msgs:
                    first_lines = [l.strip() for l in str(msgs[0]).splitlines() if l.strip()]
                    summary = next(
                        (l for l in first_lines if any(k in l for k in ("Error", "Expected", "AssertionError", "Received", "Cannot"))),
                        first_lines[0] if first_lines else "",
                    )
                else:
                    summary = ""
                failed_assertions[f"{rel_name} :: {full_title}"] = summary[:180]
            elif ar_status in ("pending", "skipped", "todo", "disabled"):
                s_skipped += 1
                counted_skipped_tests += 1
            elif ar_status == "passed":
                s_passed += 1
                counted_passed_tests += 1

        msg_lines = [l.strip() for l in str(tr.get("message") or "").splitlines() if l.strip()]
        suite_summary = next(
            (l for l in msg_lines if any(k in l for k in ("Error", "Expected", "Cannot", "Missing", "AssertionError", "SyntaxError"))),
            msg_lines[0] if msg_lines else "",
        )

        is_failed_suite = suite_status == "failed" or has_failed_assertion
        if is_failed_suite:
            counted_failed_suites += 1
            failed_suites[rel_name] = suite_summary[:180]
        else:
            counted_passed_suites += 1

        suite_stats[rel_name] = {
            "status": "failed" if is_failed_suite else (suite_status or "passed"),
            "assertion_count": len(ar_list),
            "passed_count": s_passed,
            "failed_count": s_failed,
            "skipped_count": s_skipped,
            "message": suite_summary[:180],
            "assertions": assertion_statuses,
        }

    def _int_or(key: str, fallback: int) -> int:
        val = report.get(key)
        return int(val) if isinstance(val, int) else fallback

    totals = {
        "total_suites": len(suite_stats),
        "passed_suites": _int_or("numPassedTestSuites", counted_passed_suites),
        "failed_suites": _int_or("numFailedTestSuites", counted_failed_suites),
        "total_tests": max(_int_or("numTotalTests", counted_total_tests), counted_total_tests),
        "passed_tests": _int_or("numPassedTests", counted_passed_tests),
        "failed_tests": _int_or("numFailedTests", counted_failed_tests),
        "skipped_tests": _int_or("numPendingTests", counted_skipped_tests),
    }
    return failed_suites, failed_assertions, suite_stats, totals


def extract_failures(report: Dict[str, object], repo: Path) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Backward-compatible wrapper returning (failed_suites, failed_assertions)."""
    suites, assertions, _, _ = extract_report_details(report, repo)
    return suites, assertions


def _has_workspace_self_links(nm_dir: Path, ws_real_to_rel: Dict[Path, Path]) -> bool:
    if not ws_real_to_rel or not nm_dir.is_dir():
        return False
    try:
        for entry in nm_dir.iterdir():
            if entry.is_symlink():
                try:
                    if entry.resolve() in ws_real_to_rel:
                        return True
                except OSError:
                    continue
            elif entry.name.startswith("@") and entry.is_dir():
                for child in entry.iterdir():
                    if child.is_symlink():
                        try:
                            if child.resolve() in ws_real_to_rel:
                                return True
                        except OSError:
                            continue
    except OSError:
        return False
    return False


def _mirror_node_modules_isolated(
    src_nm: Path,
    dst_nm: Path,
    wt_dir: Path,
    ws_real_to_rel: Dict[Path, Path],
    created_symlinks: List[Path],
) -> None:
    """Create a shallow node_modules mirror in base worktree that redirects workspace symlinks to wt_dir."""
    dst_nm.mkdir(parents=True, exist_ok=True)
    for entry in src_nm.iterdir():
        target_dst = dst_nm / entry.name
        if entry.is_symlink():
            try:
                resolved = entry.resolve()
            except OSError:
                resolved = entry
            if resolved in ws_real_to_rel:
                wt_pkg = (wt_dir / ws_real_to_rel[resolved]).resolve()
                if wt_pkg.exists():
                    os.symlink(str(wt_pkg), str(target_dst))
                    created_symlinks.append(target_dst)
                    continue
            os.symlink(str(entry), str(target_dst))
            created_symlinks.append(target_dst)
        elif entry.name.startswith("@") and entry.is_dir():
            scope_has_ws = False
            for child in entry.iterdir():
                if child.is_symlink():
                    try:
                        if child.resolve() in ws_real_to_rel:
                            scope_has_ws = True
                            break
                    except OSError:
                        continue
            if not scope_has_ws:
                os.symlink(str(entry.resolve()), str(target_dst))
                created_symlinks.append(target_dst)
            else:
                target_dst.mkdir(parents=True, exist_ok=True)
                for child in entry.iterdir():
                    c_dst = target_dst / child.name
                    if child.is_symlink():
                        try:
                            c_res = child.resolve()
                        except OSError:
                            c_res = child
                        if c_res in ws_real_to_rel:
                            wt_pkg = (wt_dir / ws_real_to_rel[c_res]).resolve()
                            if wt_pkg.exists():
                                os.symlink(str(wt_pkg), str(c_dst))
                                created_symlinks.append(c_dst)
                                continue
                    os.symlink(str(child.resolve()) if child.exists() else str(child), str(c_dst))
                    created_symlinks.append(c_dst)
        else:
            os.symlink(str(entry.resolve()), str(target_dst))
            created_symlinks.append(target_dst)


def generate_base_report(
    repo: Path,
    base_ref: str,
    targets: Sequence[Tuple[str, str, str]],
    out_json: Path,
    *,
    allow_empty: bool = False,
    timeout: int = DEFAULT_TEST_TIMEOUT,
) -> Dict[str, object]:
    """Checkout base_ref in a temporary git worktree, run tests, and clean up reliably."""
    if not base_ref or base_ref == EMPTY_TREE_SHA or not git_ref_sha(repo, base_ref):
        raise StructuredGateError(
            "NO_BASE_COMMIT_FOR_WORKTREE",
            f"Cannot create temporary git worktree for base '{base_ref or 'none'}': repository appears to be a single-commit "
            "or initial-commit repo without a historical parent commit. Run tests directly on HEAD or pass --base <commit> once a baseline commit exists.",
        )

    wt_dir = Path(tempfile.mkdtemp(prefix="pr_gate_base_wt_"))
    created_symlinks: List[Path] = []
    worktree_added = False

    try:
        rc, _, err = git_run(repo, "worktree", "add", "--detach", str(wt_dir), base_ref)
        if rc != 0:
            raise StructuredGateError(
                "WORKTREE_CREATE_FAILED",
                f"Failed to create temporary git worktree for '{base_ref}': {err.strip()}",
            )
        worktree_added = True

        # Dynamically discover ALL workspace package directories (never hardcode only apps/packages/web)
        pkg_files = _find_workspace_package_jsons(repo)
        ws_real_to_rel: Dict[Path, Path] = {}
        nm_candidates: List[Path] = [Path("node_modules")]
        seen_nm: set = {Path("node_modules")}
        for pf in pkg_files:
            rel_dir = Path(os.path.relpath(str(pf.parent), str(repo)))
            if str(rel_dir) != ".":
                ws_real_to_rel[pf.parent.resolve()] = rel_dir
                cand = rel_dir / "node_modules"
                if cand not in seen_nm:
                    seen_nm.add(cand)
                    nm_candidates.append(cand)

        for rel_nm in nm_candidates:
            src_nm = repo / rel_nm
            dst_nm = wt_dir / rel_nm
            if not src_nm.exists() or dst_nm.exists() or not dst_nm.parent.is_dir():
                continue
            if _has_workspace_self_links(src_nm, ws_real_to_rel):
                _mirror_node_modules_isolated(src_nm, dst_nm, wt_dir, ws_real_to_rel, created_symlinks)
            else:
                os.symlink(str(src_nm.resolve()), str(dst_nm))
                created_symlinks.append(dst_nm)

        existing_targets: List[Tuple[str, str, str]] = []
        missing_base_pkgs: List[str] = []
        for pkg_rel, runner, test_cmd in targets:
            pkg_cwd = wt_dir if pkg_rel == "." else (wt_dir / pkg_rel)
            head_has_pkg_json = pkg_rel != "." and (repo / pkg_rel / "package.json").is_file()
            base_missing_pkg = (not pkg_cwd.is_dir()) or (
                head_has_pkg_json and not (pkg_cwd / "package.json").is_file()
            )
            if base_missing_pkg:
                missing_base_pkgs.append(pkg_rel)
            else:
                existing_targets.append((pkg_rel, runner, test_cmd))

        if not existing_targets:
            empty_base: Dict[str, object] = {
                "success": True,
                "numTotalTestSuites": 0,
                "numPassedTestSuites": 0,
                "numFailedTestSuites": 0,
                "numTotalTests": 0,
                "numPassedTests": 0,
                "numFailedTests": 0,
                "numPendingTests": 0,
                "testResults": [],
                "_pr_gate_root": str(wt_dir.resolve()),
                "_pr_gate_missing_base_pkgs": missing_base_pkgs,
            }
            out_json.parent.mkdir(parents=True, exist_ok=True)
            tmp_out = out_json.with_suffix(out_json.suffix + ".tmp")
            tmp_out.write_text(json.dumps(empty_base, ensure_ascii=False), encoding="utf-8")
            os.replace(str(tmp_out), str(out_json))
            return empty_base

        rep = _run_targets_merged(wt_dir, existing_targets, out_json, allow_empty=allow_empty, timeout=timeout)
        if missing_base_pkgs:
            rep["_pr_gate_missing_base_pkgs"] = missing_base_pkgs
            tmp_out = out_json.with_suffix(out_json.suffix + ".tmp")
            tmp_out.write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
            os.replace(str(tmp_out), str(out_json))
        return rep
    finally:
        # Remove symlinks BEFORE removing worktree so real node_modules is never touched
        for sl in created_symlinks:
            try:
                if sl.is_symlink():
                    sl.unlink()
            except OSError:
                pass
        if worktree_added:
            git_run(repo, "worktree", "remove", "--force", str(wt_dir))
        shutil.rmtree(str(wt_dir), ignore_errors=True)


def _default_base_cache_path(
    repo: Path,
    base_sha: str,
    targets: Sequence[Tuple[str, str, str]] = (),
    test_cmd: str = "",
) -> Path:
    sig_payload = json.dumps(
        {
            "repo_root": str(repo.resolve()),
            "base_sha": base_sha,
            "targets": sorted(list(t) for t in targets),
            "test_cmd": test_cmd,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    sig_hash = hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"pr_gate_base_{sig_hash}_{base_sha[:12]}.json"


def _pm_exec(pm: str) -> str:
    if pm == "pnpm":
        return "pnpm exec"
    if pm == "yarn":
        return "yarn"
    if pm == "bun":
        return "bunx"
    return "npx"


def _adapt_test_script(test_script: str) -> Tuple[Optional[str], str]:
    """Adapt package.json scripts.test for non-interactive JSON reporting while preserving custom flags.

    Never appends JSON reporter flags onto compound shell scripts containing `&&`, `||`, `;`, or `|`;
    returns (detected_runner, '') so caller safely falls back to the local vitest/jest binary directly.
    """
    raw = (test_script or "").strip()
    if not raw:
        return None, ""
    low = raw.lower()
    if COMPOUND_SHELL_OP_RE.search(raw):
        if "vitest" in low:
            return "vitest", ""
        if "jest" in low or "react-scripts test" in low or "craco test" in low:
            return "jest", ""
        return None, ""
    if "vitest" in low:
        cleaned = re.sub(r"\s+--watchAll(?:=true)?\b", "", raw)
        cleaned = re.sub(r"\s+--watch(?!\s*=\s*false)\b", "", cleaned)
        cleaned = re.sub(r"\s+-w\b", "", cleaned)
        if not re.search(r"\bvitest\s+run\b", cleaned) and "--run" not in cleaned:
            cleaned = re.sub(r"\bvitest\b", "vitest run", cleaned, count=1)
        return "vitest", cleaned.strip()

    if "jest" in low or "react-scripts test" in low or "craco test" in low:
        cleaned = re.sub(r"\s+--watch(?!All)(?:=true)?\b", "", raw)
        if "--watchAll=false" not in cleaned:
            cleaned = f"{cleaned} --watchAll=false"
        if not re.search(r"\bCI=", cleaned):
            cleaned = f"CI=true {cleaned}"
        return "jest", cleaned.strip()

    return None, ""


def _normalize_pkg_args(pkg_arg: Union[str, Sequence[str]]) -> List[str]:
    if not pkg_arg:
        return []
    raw_items: List[str] = [pkg_arg] if isinstance(pkg_arg, str) else list(pkg_arg)
    out: List[str] = []
    for item in raw_items:
        for piece in str(item).split(","):
            tok = piece.strip()
            if tok:
                out.append(tok)
    return out


def _validate_and_resolve_pkg_dirs(
    repo: Path,
    pkg_items: Sequence[str],
    packages: Sequence[Dict[str, object]],
) -> List[Tuple[str, Optional[Dict[str, object]]]]:
    """Validate every user-supplied --pkg against real repo directories or workspace package names/paths."""
    repo_res = repo.resolve()
    by_dir: Dict[str, Dict[str, object]] = {str(p.get("rel_dir", ".")): p for p in packages}
    by_name: Dict[str, Dict[str, object]] = {}
    for p in packages:
        pname = str(p.get("name", "")).strip()
        if pname and pname not in by_name:
            by_name[pname] = p

    known_labels = sorted(
        {str(p.get("rel_dir", ".")) for p in packages}
        | {str(p.get("name", "")).strip() for p in packages if str(p.get("name", "")).strip()}
    )

    resolved: List[Tuple[str, Optional[Dict[str, object]]]] = []
    seen_dirs: set = set()
    for raw in pkg_items:
        norm = raw.replace("\\", "/").strip()
        while norm.startswith("./"):
            norm = norm[2:]
        norm_stripped = norm.rstrip("/") or "."

        matched_dir: Optional[str] = None
        matched_pkg: Optional[Dict[str, object]] = None

        if norm_stripped in by_dir:
            matched_dir = norm_stripped
            matched_pkg = by_dir[norm_stripped]
        elif raw in by_name:
            matched_pkg = by_name[raw]
            matched_dir = str(matched_pkg.get("rel_dir", "."))
        elif norm_stripped in by_name:
            matched_pkg = by_name[norm_stripped]
            matched_dir = str(matched_pkg.get("rel_dir", "."))
        else:
            cand = (repo_res / norm_stripped).resolve()
            in_repo = (cand == repo_res) or str(cand).startswith(str(repo_res) + os.sep)
            if in_repo and cand.is_dir():
                rel = os.path.relpath(str(cand), str(repo_res)).replace("\\", "/")
                matched_dir = "." if rel == "." else rel
                matched_pkg = by_dir.get(matched_dir)

        if matched_dir is None:
            known_hint = f" (known packages: {', '.join(known_labels[:8])})" if known_labels else ""
            raise StructuredGateError(
                "INVALID_PKG",
                f"Invalid --pkg '{raw}': directory does not exist under '{repo_res}' and does not match any workspace package name or path{known_hint}.",
            )

        cand_check = repo_res if matched_dir == "." else (repo_res / matched_dir)
        if not cand_check.is_dir():
            raise StructuredGateError(
                "INVALID_PKG",
                f"Invalid --pkg '{raw}': resolved directory '{matched_dir}' does not exist under '{repo_res}'.",
            )

        if matched_dir not in seen_dirs:
            seen_dirs.add(matched_dir)
            resolved.append((matched_dir, matched_pkg))
    return resolved


def _resolve_targets(
    repo: Path,
    runner_arg: str,
    test_cmd_arg: str,
    pkg_arg: Union[str, Sequence[str]] = "",
    *,
    all_pkgs: bool = False,
    changed_files: Optional[Sequence[str]] = None,
) -> Tuple[str, List[Tuple[str, str, str]]]:
    """Resolve (primary_runner, [(pkg_rel_dir, runner, cmd), ...]). Returns ('none', []) when no runner exists.

    In Monorepos without `--pkg` or `--all-pkgs`, automatically narrows execution to touched workspace
    sub-package(s) when changes stay isolated to non-shared sub-packages; falls back to all sub-packages
    when root files or shared workspace packages (depended on by sibling packages) are touched.
    Raises StructuredGateError('INVALID_PKG', ...) if any supplied `--pkg` is invalid or missing.
    """
    stack_info = detect_repo_stack(repo)
    pm = str(stack_info.get("package_manager", "npm"))
    exec_p = _pm_exec(pm)
    packages = stack_info.get("packages", [])
    pkg_items = _normalize_pkg_args(pkg_arg)
    validated_pkgs: List[Tuple[str, Optional[Dict[str, object]]]] = []
    if pkg_items:
        validated_pkgs = _validate_and_resolve_pkg_dirs(repo, pkg_items, packages)  # type: ignore[arg-type]

    if test_cmd_arg:
        inferred = runner_arg
        if inferred == "auto":
            inferred = "vitest" if "vitest" in test_cmd_arg.lower() else "jest"
        if validated_pkgs:
            return inferred, [(pdir, inferred, test_cmd_arg) for pdir, _ in validated_pkgs]
        return inferred, [(".", inferred, test_cmd_arg)]

    def _resolve_pkg(pkg: Dict[str, object]) -> Optional[Tuple[str, str, str]]:
        rel_dir = str(pkg.get("rel_dir", "."))
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
        deps = {str(d).lower() for d in (pkg.get("deps") or [])}
        pkg_dir = repo if rel_dir == "." else (repo / rel_dir)

        compound_runner_hint: Optional[str] = None
        for script_key in ("test", "test:unit"):
            test_script = str(scripts.get(script_key, "")) if isinstance(scripts, dict) else ""
            script_runner, adapted = _adapt_test_script(test_script)
            if script_runner and adapted:
                r = script_runner if runner_arg == "auto" else runner_arg
                return (rel_dir, r, adapted)
            if script_runner and not adapted and compound_runner_hint is None:
                compound_runner_hint = script_runner

        has_vitest = "vitest" in deps or any(pkg_dir.glob("vitest.config.*")) or compound_runner_hint == "vitest"
        has_jest = "jest" in deps or "ts-jest" in deps or any(pkg_dir.glob("jest.config.*")) or compound_runner_hint == "jest"
        node_env = build_node_env(repo, extra_bin_dirs=[pkg_dir / "node_modules" / ".bin"])
        if has_vitest:
            r = "vitest" if runner_arg == "auto" else runner_arg
            cmd = "vitest run" if resolve_js_bin("vitest", pkg_dir, repo, node_env) else f"{exec_p} vitest run"
            return (rel_dir, r, cmd)
        if has_jest:
            r = "jest" if runner_arg == "auto" else runner_arg
            cmd = "CI=true jest --watchAll=false" if resolve_js_bin("jest", pkg_dir, repo, node_env) else f"CI=true {exec_p} jest --watchAll=false"
            return (rel_dir, r, cmd)
        return None

    if validated_pkgs:
        explicit_hits: List[Tuple[str, str, str]] = []
        for pdir, pkg_obj in validated_pkgs:
            if pkg_obj is None:
                pkg_json_p = (repo if pdir == "." else (repo / pdir)) / "package.json"
                scripts_d: Dict[str, object] = {}
                deps_l: List[str] = []
                if pkg_json_p.is_file():
                    try:
                        raw_pj = json.loads(pkg_json_p.read_text(encoding="utf-8"))
                        if isinstance(raw_pj, dict):
                            if isinstance(raw_pj.get("scripts"), dict):
                                scripts_d = raw_pj["scripts"]
                            for field in ("dependencies", "devDependencies", "peerDependencies"):
                                fv = raw_pj.get(field)
                                if isinstance(fv, dict):
                                    deps_l.extend(str(k) for k in fv.keys())
                    except (OSError, json.JSONDecodeError):
                        pass
                pkg_obj = {"rel_dir": pdir, "scripts": scripts_d, "deps": deps_l}
            hit = _resolve_pkg(pkg_obj)
            if hit:
                explicit_hits.append(hit)
        if explicit_hits:
            return explicit_hits[0][1], explicit_hits
        return "none", []

    sub_packages = [p for p in packages if str(p.get("rel_dir", ".")) != "."]
    root_pkg = next((p for p in packages if str(p.get("rel_dir", ".")) == "."), None)
    has_root_ws_cfg = any(repo.glob("vitest.workspace.*"))

    # In Monorepos without a root vitest.workspace.*, resolve sub-packages first so root-hoisted
    # vitest/jest devDependencies never short-circuit workspace sub-package tests.
    if sub_packages and not has_root_ws_cfg:
        sub_target_pairs: List[Tuple[Dict[str, object], Tuple[str, str, str]]] = []
        for pkg in sub_packages:
            hit = _resolve_pkg(pkg)
            if hit:
                sub_target_pairs.append((pkg, hit))
        if sub_target_pairs:
            if not all_pkgs and changed_files:
                clean_files = [
                    f for f in changed_files
                    if f and not is_internal_gate_path(f) and not is_lockfile_path(f)
                ]
                touched_dirs = {_resolve_file_package_dir(f, packages) for f in clean_files}  # type: ignore[arg-type]
                touched_sub_dirs = {d for d in touched_dirs if d != "."}
                if touched_sub_dirs and "." not in touched_dirs:
                    _, downstream_consumer_pkgs = find_touched_shared_packages(
                        repo, clean_files, packages=packages  # type: ignore[arg-type]
                    )
                    if not downstream_consumer_pkgs:
                        narrowed = [
                            hit for pkg, hit in sub_target_pairs
                            if str(pkg.get("rel_dir", ".")) in touched_sub_dirs
                        ]
                        if narrowed:
                            return narrowed[0][1], narrowed
            all_sub_targets = [hit for _, hit in sub_target_pairs]
            return all_sub_targets[0][1], all_sub_targets

    if root_pkg is not None:
        hit = _resolve_pkg(root_pkg)
        if hit:
            return hit[1], [hit]

    return "none", []


def _compute_diff_result(
    base_report: Dict[str, object],
    head_report: Dict[str, object],
    repo: Path,
    *,
    runner: str,
    resolved_base: Optional[str],
    base_path: Path,
    base_commit: Optional[str] = None,
    used_merge_base: bool = False,
    allow_shrinkage: bool = False,
    allow_skipped: bool = False,
) -> Dict[str, object]:
    base_suites, base_assertions, base_suite_stats, base_totals = extract_report_details(base_report, repo)
    head_suites, head_assertions, head_suite_stats, head_totals = extract_report_details(head_report, repo)

    new_failed_suites = sorted(set(head_suites) - set(base_suites))
    fixed_suites = sorted(set(base_suites) - set(head_suites))
    new_failed_assertions = sorted(set(head_assertions) - set(base_assertions))
    fixed_assertions = sorted(set(base_assertions) - set(head_assertions))

    # Assertion-level passed -> skipped/pending/todo & vanished-passed regression guards
    base_passed_assertions = {
        f"{suite} :: {title}"
        for suite, st in base_suite_stats.items()
        for title, status in (st.get("assertions") or {}).items()  # type: ignore[union-attr]
        if status == "passed"
    }
    head_all_assertions = {
        f"{suite} :: {title}"
        for suite, st in head_suite_stats.items()
        for title in (st.get("assertions") or {}).keys()  # type: ignore[union-attr]
    }
    vanished_passed_assertions = sorted(base_passed_assertions - head_all_assertions)
    head_skipped_assertions = {
        f"{suite} :: {title}": str(status)
        for suite, st in head_suite_stats.items()
        for title, status in (st.get("assertions") or {}).items()  # type: ignore[union-attr]
        if status in ("skipped", "pending", "todo", "disabled")
    }
    new_skipped_from_passed: List[Dict[str, str]] = [
        {"test": t, "base_status": "passed", "head_status": head_skipped_assertions[t]}
        for t in sorted(base_passed_assertions & set(head_skipped_assertions))
    ]

    # Seal suite-load-crash masking: suite had assertions (or passed) in base, now crashes on load with 0 assertions in head
    new_suite_load_crashes: List[Dict[str, object]] = []
    crash_by_suite: Dict[str, Dict[str, object]] = {}
    for rel_name, h_st in sorted(head_suite_stats.items()):
        if h_st["status"] == "failed" and int(h_st["assertion_count"]) == 0:
            b_st = base_suite_stats.get(rel_name)
            if b_st is None or int(b_st["assertion_count"]) > 0 or b_st["status"] != "failed":
                crash_entry: Dict[str, object] = {
                    "code": "NEW_SUITE_LOAD_CRASH",
                    "suite": rel_name,
                    "base_assertions": int(b_st["assertion_count"]) if b_st else 0,
                    "head_assertions": 0,
                    "error": str(h_st["message"] or "Suite crashed before executing any assertions (assertionResults is empty)."),
                }
                new_suite_load_crashes.append(crash_entry)
                crash_by_suite[rel_name] = crash_entry

    new_failures_list: List[Dict[str, object]] = []
    seen_new_fail_suites: set = set()
    for s in new_failed_suites:
        seen_new_fail_suites.add(s)
        entry: Dict[str, object] = {"suite": s, "error": head_suites[s]}
        if s in crash_by_suite:
            entry["code"] = "NEW_SUITE_LOAD_CRASH"
        new_failures_list.append(entry)
    for crash in new_suite_load_crashes:
        s = str(crash["suite"])
        if s not in seen_new_fail_suites:
            seen_new_fail_suites.add(s)
            new_failures_list.append({
                "suite": s,
                "code": "NEW_SUITE_LOAD_CRASH",
                "error": str(crash["error"]),
            })

    # Detect test-count / pass-count shrinkage & .skip spikes
    warnings: List[Dict[str, object]] = []
    shrinkage_blocked = False
    base_total = base_totals["total_tests"]
    head_total = head_totals["total_tests"]
    base_passed = base_totals["passed_tests"]
    head_passed = head_totals["passed_tests"]
    base_skipped = base_totals["skipped_tests"]
    head_skipped = head_totals["skipped_tests"]

    total_drop = base_total - head_total
    passed_drop = base_passed - head_passed
    skipped_inc = head_skipped - base_skipped

    if base_total >= 4 and head_total < base_total * 0.5:
        if not allow_shrinkage:
            shrinkage_blocked = True
        warnings.append({
            "code": "TEST_COUNT_SEVERE_SHRINKAGE",
            "severity": "ERROR" if not allow_shrinkage else "WARN",
            "message": f"Total tests dropped sharply from {base_total} to {head_total} (-{total_drop}, -{total_drop / base_total:.0%}); pass --allow-shrinkage only if intentional.",
        })
    elif total_drop > 0 and (total_drop >= 5 or (base_total > 0 and total_drop / base_total >= 0.20)):
        warnings.append({
            "code": "TEST_COUNT_SHRINKAGE",
            "severity": "WARN",
            "message": f"Total tests dropped from {base_total} to {head_total} (-{total_drop}, -{total_drop / base_total:.0%}); verify tests were not accidentally dropped.",
        })

    if (
        base_passed >= 4
        and head_passed < base_passed * 0.5
        and len(new_failures_list) == 0
        and len(new_failed_assertions) == 0
    ):
        if not allow_shrinkage:
            shrinkage_blocked = True
        warnings.append({
            "code": "PASSED_TESTS_SEVERE_SHRINKAGE",
            "severity": "ERROR" if not allow_shrinkage else "WARN",
            "message": f"Passed tests dropped sharply from {base_passed} to {head_passed} (-{passed_drop}) with 0 reported failures; verify tests were not deleted or skipped.",
        })
    elif passed_drop > 0 and (passed_drop >= 5 or (base_passed > 0 and passed_drop / base_passed >= 0.20)):
        warnings.append({
            "code": "PASSED_TESTS_SHRINKAGE",
            "severity": "WARN",
            "message": f"Passed tests dropped from {base_passed} to {head_passed} (-{passed_drop}, -{passed_drop / base_passed:.0%}).",
        })

    skipped_regression_blocked = False
    if new_skipped_from_passed:
        if not allow_skipped:
            skipped_regression_blocked = True
        warnings.append({
            "code": "PASSED_TO_SKIPPED_REGRESSION",
            "severity": "ERROR" if not allow_skipped else "WARN",
            "message": (
                f"{len(new_skipped_from_passed)} previously passing assertion(s) became skipped/pending/todo in HEAD "
                f"(e.g. {new_skipped_from_passed[0]['test']}); do not bypass failing tests with .skip() "
                "(pass --allow-skipped only if intentionally disabling tests; --allow-shrinkage does not exempt .skip)."
            ),
        })
    elif skipped_inc > 0 and (skipped_inc >= 3 or (base_total > 0 and skipped_inc / base_total >= 0.15)):
        warnings.append({
            "code": "SKIPPED_TESTS_INCREASED",
            "severity": "WARN",
            "message": f"Skipped/pending tests increased from {base_skipped} to {head_skipped} (+{skipped_inc}); verify .skip() was not used to hide regressions.",
        })

    vanished_assertions_blocked = False
    if vanished_passed_assertions:
        if not allow_shrinkage:
            vanished_assertions_blocked = True
        warnings.append({
            "code": "VANISHED_PASSED_ASSERTIONS",
            "severity": "ERROR" if not allow_shrinkage else "WARN",
            "message": (
                f"{len(vanished_passed_assertions)} previously passing assertion(s) vanished in HEAD "
                f"(e.g. {vanished_passed_assertions[0]}); do not delete passing tests to bypass failures "
                "(pass --allow-shrinkage only if intentionally removing/renaming tests)."
            ),
        })

    ok = (
        len(new_failures_list) == 0
        and len(new_failed_assertions) == 0
        and len(new_suite_load_crashes) == 0
        and not shrinkage_blocked
        and not skipped_regression_blocked
        and not vanished_assertions_blocked
    )

    if ok:
        status = "PASS"
    elif new_failures_list or new_failed_assertions or new_suite_load_crashes:
        status = "REGRESSION"
    elif skipped_regression_blocked:
        status = "SKIPPED_REGRESSION"
    elif vanished_assertions_blocked:
        status = "VANISHED_ASSERTIONS_BLOCKED"
    else:
        status = "SHRINKAGE_BLOCKED"

    return {
        "ok": ok,
        "status": status,
        "runner": runner,
        "base_ref": resolved_base,
        "base_commit": base_commit or resolved_base,
        "used_merge_base": used_merge_base,
        "base_json": str(base_path),
        "base_passed": base_totals["passed_suites"],
        "base_failed": base_totals["failed_suites"],
        "head_passed": head_totals["passed_suites"],
        "head_failed": head_totals["failed_suites"],
        "base_total_tests": base_total,
        "head_total_tests": head_total,
        "base_passed_tests": base_passed,
        "head_passed_tests": head_passed,
        "base_skipped_tests": base_skipped,
        "head_skipped_tests": head_skipped,
        "new_failures": new_failures_list,
        "new_assertion_failures": [{"test": t, "error": head_assertions[t]} for t in new_failed_assertions],
        "new_suite_load_crashes": new_suite_load_crashes,
        "new_skipped_from_passed": new_skipped_from_passed,
        "vanished_passed_assertions": vanished_passed_assertions,
        "warnings": warnings,
        "fixed_suites": fixed_suites,
        "fixed_assertions": fixed_assertions,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Diff full test-suite failures (suite + assertion level) between base and HEAD.")
    ap.add_argument("--repo", default=".", help="Git repository path")
    ap.add_argument("--base", default="auto", help="Base git ref for --generate-base (default: auto-detect)")
    ap.add_argument("--base-json", default="", help="Path to base branch JSON report (auto-scoped if omitted with --generate-base)")
    ap.add_argument("--head-json", default="", help="Output path for HEAD JSON report (uses unique temp file if omitted)")
    ap.add_argument("--generate-base", action="store_true", help="Generate base-branch JSON automatically via temporary git worktree")
    ap.add_argument("--force-base", action="store_true", help="Force regenerating --base-json even if cached file exists")
    ap.add_argument("--test-cmd", default="", help="Override test command (auto-detected from package.json by default)")
    ap.add_argument("--runner", choices=["auto", "vitest", "jest"], default="auto", help="Test runner JSON flag style")
    ap.add_argument("--pkg", action="append", default=[], help="Target monorepo sub-package relative directory or workspace package name (repeatable)")
    ap.add_argument("--all-pkgs", action="store_true", help="Force running all monorepo workspace packages even when only specific sub-package(s) changed")
    ap.add_argument("--reuse-head", action="store_true", help="Reuse existing --head-json without re-running tests")
    ap.add_argument("--allow-empty", action="store_true", help="Allow 0-suite / 0-test JSON reports without failing EMPTY_TEST_REPORT (auto-passes --passWithNoTests)")
    ap.add_argument("--allow-shrinkage", action="store_true", help="Allow deleted/renamed passing assertions or >50%% test-count shrinkage (does NOT exempt .skip() regressions; use --allow-skipped)")
    ap.add_argument("--allow-skipped", action="store_true", help="Allow previously passing assertions to become .skip()/pending/todo (decoupled from --allow-shrinkage)")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TEST_TIMEOUT, help=f"Per-package test execution timeout in seconds (default: {DEFAULT_TEST_TIMEOUT})")
    args = ap.parse_args()

    if args.timeout <= 0:
        err_msg = f"--timeout must be a positive integer (got {args.timeout})."
        print(json.dumps({"ok": False, "status": "INVALID_ARGS", "error": err_msg}, indent=2, ensure_ascii=False))
        print(f"ERROR: {err_msg}", file=sys.stderr)
        sys.exit(2)

    repo = Path(args.repo).resolve()
    needs_runner = (not args.reuse_head) or (args.generate_base and (args.force_base or not args.base_json or not Path(args.base_json).is_file()))
    if needs_runner and (not repo.exists() or not repo.is_dir()):
        err_msg = f"Target --repo path does not exist or is not a directory: {repo}"
        print(json.dumps({"ok": False, "status": "INVALID_REPO", "error": err_msg}, indent=2, ensure_ascii=False))
        print(f"ERROR: {err_msg}", file=sys.stderr)
        sys.exit(2)

    narrow_files: Optional[List[str]] = None
    if needs_runner and not args.pkg and not args.all_pkgs and not args.test_cmd:
        diff_ctx = collect_diff_context(repo, base=args.base)
        narrow_files = list(diff_ctx.get("changed_files", []))  # type: ignore[arg-type]

    try:
        runner, targets = _resolve_targets(
            repo,
            args.runner,
            args.test_cmd,
            pkg_arg=args.pkg,
            all_pkgs=args.all_pkgs,
            changed_files=narrow_files,
        )
    except StructuredGateError as exc:
        print(json.dumps({"ok": False, "status": exc.status, "error": str(exc)}, indent=2, ensure_ascii=False))
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)

    resolved_base, base_info = resolve_base_ref(repo, args.base)
    fallback_sha = str(base_info.get("base_sha") or "unknown")
    effective_base_ref = str(resolved_base or "")
    base_sha = fallback_sha
    used_merge_base = False
    if resolved_base and resolved_base != EMPTY_TREE_SHA:
        rc_mb, mb_out, _ = git_run(repo, "merge-base", resolved_base, "HEAD")
        if rc_mb == 0 and mb_out.strip():
            effective_base_ref = mb_out.strip()
            base_sha = effective_base_ref
            used_merge_base = True

    # Determine whether we actually need to execute tests (vs offline diffing two pre-built JSON files)
    if runner == "none" and needs_runner:
        out = {
            "ok": True,
            "skipped": True,
            "status": "SKIPPED_NO_TEST_RUNNER",
            "runner": "none",
            "base_ref": resolved_base,
            "base_commit": effective_base_ref or resolved_base,
            "used_merge_base": used_merge_base,
            "message": "No Vitest or Jest test runner detected in package.json (pass --test-cmd for a custom JSON-compatible runner).",
            "new_failures": [],
            "new_assertion_failures": [],
            "new_suite_load_crashes": [],
            "new_skipped_from_passed": [],
            "vanished_passed_assertions": [],
            "warnings": [
                {
                    "code": "SKIPPED_NO_TEST_RUNNER",
                    "severity": "WARN",
                    "message": "Repository has no automated Vitest/Jest test runner configured; full test diff was skipped.",
                }
            ],
            "fixed_suites": [],
            "fixed_assertions": [],
        }
        print(json.dumps(out, indent=2, ensure_ascii=False))
        sys.exit(0)

    if args.base_json:
        base_path = Path(args.base_json)
    elif args.generate_base:
        base_path = _default_base_cache_path(repo, base_sha, targets=targets, test_cmd=args.test_cmd)
    else:
        err_msg = "Provide --base-json <path> or pass --generate-base to compute baseline automatically."
        print(json.dumps({"ok": False, "status": "INVALID_ARGS", "error": err_msg}, indent=2, ensure_ascii=False))
        print(f"ERROR: {err_msg}", file=sys.stderr)
        sys.exit(2)

    cleanup_head_tmp = False
    if args.head_json:
        head_path = Path(args.head_json)
    else:
        fd, tmp_name = tempfile.mkstemp(prefix="pr_gate_head_", suffix=".json")
        os.close(fd)
        head_path = Path(tmp_name)
        cleanup_head_tmp = True

    try:
        if args.generate_base and (args.force_base or not base_path.is_file()):
            base_report = generate_base_report(
                repo,
                effective_base_ref,
                targets,
                base_path,
                allow_empty=args.allow_empty,
                timeout=args.timeout,
            )
        else:
            if not base_path.is_file():
                raise StructuredGateError(
                    "MISSING_BASE_REPORT",
                    f"Base test report not found at {base_path}. Re-run with --generate-base to build it automatically.",
                )
            base_report = _validate_report_json(base_path, "base-json", allow_empty=args.allow_empty)

        if args.reuse_head:
            head_report = _validate_report_json(head_path, "reuse-head", allow_empty=args.allow_empty)
        else:
            head_report = _run_targets_merged(repo, targets, head_path, allow_empty=args.allow_empty, timeout=args.timeout)
    except StructuredGateError as exc:
        print(json.dumps({"ok": False, "status": exc.status, "error": str(exc)}, indent=2, ensure_ascii=False))
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "status": "ERROR", "error": str(exc)}, indent=2, ensure_ascii=False))
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
    finally:
        if cleanup_head_tmp and head_path.exists():
            try:
                head_path.unlink()
            except OSError:
                pass

    out = _compute_diff_result(
        base_report,
        head_report,
        repo,
        runner=runner,
        resolved_base=resolved_base,
        base_path=base_path,
        base_commit=effective_base_ref,
        used_merge_base=used_merge_base,
        allow_shrinkage=args.allow_shrinkage,
        allow_skipped=args.allow_skipped,
    )
    out["scoped_packages"] = [t[0] for t in targets]
    print(json.dumps(out, indent=2, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
