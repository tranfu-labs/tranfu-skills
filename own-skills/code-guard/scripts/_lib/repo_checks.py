"""G8 repository check, lint, and typecheck runner (tsc / vue-tsc / svelte-check + tsconfig Project References)."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from _lib.git_env import (
    _resolve_file_package_dir,
    build_node_env,
    find_touched_shared_packages,
    resolve_js_bin,
)
from _lib.js_lexer import parse_jsonc_file


def _get_check_timeout() -> int:
    raw = (
        os.environ.get("CODE_GUARD_CHECK_TIMEOUT", "").strip()
        or os.environ.get("PR_GATE_CHECK_TIMEOUT", "").strip()
    )
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return 120


def _is_pure_solution_tsconfig(cfg_data: Dict[str, object]) -> bool:
    """Return True iff cfg_data is a pure solution-style tsconfig (`files: []` with no `include`, or refs-only)."""
    refs = cfg_data.get("references")
    if not isinstance(refs, list) or len(refs) == 0:
        return False
    inc = cfg_data.get("include")
    if isinstance(inc, list) and len(inc) > 0:
        return False
    files_val = cfg_data.get("files")
    if isinstance(files_val, list):
        return len(files_val) == 0
    return "include" not in cfg_data and "files" not in cfg_data and "extends" not in cfg_data


def _resolve_tsconfig_reference_targets(root_tsconfig: Path, max_depth: int = 1) -> List[Path]:
    """Resolve `references[].path` from a tsconfig (dir or .json file, max 1 recursion level).

    Preserves non-pure-solution root tsconfigs (e.g. Vite 3/4/5.0-5.3 with `include: ["src"]` +
    `references: [{ path: "./tsconfig.node.json" }]`) alongside their referenced targets so `src/`
    typechecking is never dropped.
    """
    targets: List[Path] = []
    seen_targets: Set[Path] = set()
    visited_solution: Set[Path] = set()

    def _walk(cfg_file: Path, depth: int) -> None:
        try:
            rp = cfg_file.resolve()
        except OSError:
            return
        if rp in visited_solution or not cfg_file.is_file():
            return
        visited_solution.add(rp)
        data = parse_jsonc_file(cfg_file)
        refs = data.get("references")
        if not isinstance(refs, list) or not refs:
            if rp not in seen_targets:
                seen_targets.add(rp)
                targets.append(cfg_file)
            return

        if not _is_pure_solution_tsconfig(data):
            if rp not in seen_targets:
                seen_targets.add(rp)
                targets.append(cfg_file)

        child_configs: List[Path] = []
        for entry in refs:
            if not isinstance(entry, dict):
                continue
            raw_ref = str(entry.get("path", "")).strip()
            if not raw_ref:
                continue
            cand = cfg_file.parent / raw_ref
            if cand.is_dir():
                cand = cand / "tsconfig.json"
            elif cand.suffix.lower() != ".json":
                if (cand / "tsconfig.json").is_file():
                    cand = cand / "tsconfig.json"
                elif cand.with_suffix(".json").is_file():
                    cand = cand.with_suffix(".json")
            if cand.is_file():
                child_configs.append(cand)

        if not child_configs:
            if rp not in seen_targets:
                seen_targets.add(rp)
                targets.append(cfg_file)
            return

        for child in child_configs:
            try:
                child_rp = child.resolve()
            except OSError:
                continue
            if depth < max_depth:
                child_data = parse_jsonc_file(child)
                if _is_pure_solution_tsconfig(child_data):
                    _walk(child, depth + 1)
                    continue
            if child_rp not in seen_targets:
                seen_targets.add(child_rp)
                targets.append(child)

    _walk(root_tsconfig, 0)
    return targets


def _is_missing_binary_failure(rc: int, combined_out: str, pkg_dir: Path, repo: Path) -> bool:
    if rc == 127:
        return True
    low = combined_out.lower()
    no_nm = not (pkg_dir / "node_modules").exists() and not (repo / "node_modules").exists()
    if no_nm and (
        "command not found" in low
        or "not recognized as an internal" in low
        or "err_pnpm_no_script" in low
        or ("sh: " in low and "not found" in low)
    ):
        return True
    return False


def _is_bare_tsc_noemit_script(
    script_val: str,
    tsconfig_data: Optional[Dict[str, object]] = None,
) -> bool:
    """Return True if a package.json typecheck script invokes bare `tsc --noEmit` / `vue-tsc --noEmit`,
    or bare `tsc` / `vue-tsc` (without `-p`/`-b`) when root tsconfig sets `compilerOptions.noEmit: true`.
    """
    raw = (script_val or "").strip()
    if not raw:
        return False
    if not re.search(r"\b(?:vue-)?tsc\b", raw):
        return False
    if re.search(r"(?:^|\s)(?:-p|--project|-b|--build)(?:\s|=|$)", raw):
        return False
    if "--noEmit" in raw:
        return True
    if isinstance(tsconfig_data, dict):
        co = tsconfig_data.get("compilerOptions")
        if isinstance(co, dict) and co.get("noEmit") is True:
            return True
    return False


def _pkg_has_own_typecheck_script(pkg: Dict[str, object], is_svelte: bool = False) -> bool:
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    if any(isinstance(scripts.get(k), str) and str(scripts.get(k, "")).strip() for k in ("typecheck", "type-check")):
        return True
    if is_svelte and isinstance(scripts.get("check"), str) and str(scripts.get("check", "")).strip():
        return True
    return False


def _run_repo_checks_and_tsc(
    repo: Path,
    stack_info: Dict[str, object],
    changed_files: Sequence[str],
    tier: str = "T1",
) -> Tuple[List[Dict[str, object]], List[Dict[str, object]], List[str]]:
    errors: List[Dict[str, object]] = []
    warnings: List[Dict[str, object]] = []
    notes: List[str] = []
    pm = str(stack_info.get("package_manager", "npm"))
    packages = stack_info.get("packages", [])
    repo_tags = {str(t).lower() for t in stack_info.get("stack_tags", [])}
    check_timeout = _get_check_timeout()

    target_pkgs: List[Dict[str, object]] = []
    target_pkg_dirs: Set[str] = set()
    touched_sub_pkgs: List[Dict[str, object]] = []
    for pkg in packages:
        rel_dir = str(pkg.get("rel_dir", "."))
        if rel_dir == ".":
            target_pkgs.append(pkg)
            target_pkg_dirs.add(rel_dir)
        elif any(f.startswith(rel_dir.rstrip("/") + "/") for f in changed_files):
            target_pkgs.append(pkg)
            target_pkg_dirs.add(rel_dir)
            touched_sub_pkgs.append(pkg)

    shared_pkgs, downstream_consumer_pkgs = find_touched_shared_packages(
        repo, changed_files, packages=packages  # type: ignore[arg-type]
    )
    downstream_only_dirs: Set[str] = set()
    if downstream_consumer_pkgs:
        pkg_by_dir = {str(p.get("rel_dir", ".")): p for p in packages}
        for consumer_dir in downstream_consumer_pkgs:
            if consumer_dir not in target_pkg_dirs and consumer_dir in pkg_by_dir:
                target_pkgs.append(pkg_by_dir[consumer_dir])
                target_pkg_dirs.add(consumer_dir)
                downstream_only_dirs.add(consumer_dir)

    has_root_file_changes = any(
        _resolve_file_package_dir(f, packages) == "." for f in changed_files  # type: ignore[arg-type]
    )
    skip_root_lint = False
    skip_root_typecheck = False
    if touched_sub_pkgs and not has_root_file_changes:
        skip_root_lint = all(
            isinstance((p.get("scripts") or {}).get("lint"), str)
            and str((p.get("scripts") or {}).get("lint", "")).strip()
            for p in touched_sub_pkgs
        )
        if not shared_pkgs:
            skip_root_typecheck = all(
                _pkg_has_own_typecheck_script(
                    p,
                    is_svelte=bool(
                        {"svelte", "@sveltejs/kit", "svelte-check"} & {str(d).lower() for d in (p.get("deps") or [])}
                    ),
                )
                for p in touched_sub_pkgs
            )

    if shared_pkgs:
        ds_label = ", ".join(downstream_consumer_pkgs) if downstream_consumer_pkgs else "root"
        notes.append(
            f"shared workspace package(s) touched ({', '.join(shared_pkgs)}); "
            f"enforcing root & downstream typecheck ({ds_label})"
        )

    if not target_pkgs and (repo / "tsconfig.json").is_file():
        target_pkgs.append({"rel_dir": ".", "scripts": {}, "deps": []})

    for pkg in target_pkgs:
        rel_dir = str(pkg.get("rel_dir", "."))
        is_downstream_only = rel_dir in downstream_only_dirs
        pkg_dir = repo if rel_dir == "." else (repo / rel_dir)
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
        pkg_deps = {str(d).lower() for d in (pkg.get("deps") or [])}

        pkg_env = build_node_env(repo, extra_bin_dirs=[pkg_dir / "node_modules" / ".bin"])
        pm_bin = resolve_js_bin(pm, pkg_dir, repo, pkg_env) or pm

        is_svelte_pkg = (
            "svelte" in pkg_deps
            or "@sveltejs/kit" in pkg_deps
            or "svelte-check" in pkg_deps
            or (rel_dir == "." and "svelte" in repo_tags)
            or any(
                f.endswith(".svelte") and (rel_dir == "." or f.startswith(rel_dir.rstrip("/") + "/"))
                for f in changed_files
            )
        )

        # 1. Run check:* scripts via detected package manager (skip for untouched downstream consumers)
        check_scripts = [] if is_downstream_only else sorted(k for k in scripts if isinstance(k, str) and k.startswith("check:"))
        for script_name in check_scripts:
            cmd = [pm_bin, "run", script_name]
            try:
                proc = subprocess.run(cmd, cwd=str(pkg_dir), env=pkg_env, capture_output=True, text=True, timeout=check_timeout)
                if proc.returncode != 0:
                    tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-8:]
                    errors.append({
                        "gate": "G8_REPO_CHECK_FAILED",
                        "file": f"{rel_dir}: {pm} run {script_name}",
                        "message": f"Repo script '{pm} run {script_name}' in '{rel_dir}' failed (exit {proc.returncode}).",
                        "leftovers": tail,
                    })
                else:
                    notes.append(f"repo check passed: {pm} run {script_name} ({rel_dir})")
            except subprocess.TimeoutExpired as exc:
                errors.append({
                    "gate": "G8_REPO_CHECK_TIMEOUT",
                    "file": f"{rel_dir}: {pm} run {script_name}",
                    "message": f"Repo script '{pm} run {script_name}' in '{rel_dir}' timed out after {exc.timeout}s.",
                })
            except Exception as exc:
                errors.append({
                    "gate": "G8_REPO_CHECK_FAILED",
                    "file": f"{rel_dir}: {pm} run {script_name}",
                    "message": f"Failed to execute '{pm} run {script_name}': {exc}",
                })

        # 2. Run standard `lint` script if defined in package.json
        if not is_downstream_only and isinstance(scripts.get("lint"), str) and scripts["lint"].strip():
            if rel_dir == "." and skip_root_lint:
                notes.append("skipped root aggregate lint (covered by touched monorepo sub-package lint scripts)")
            else:
                lint_cmd = [pm_bin, "run", "lint"]
                try:
                    proc = subprocess.run(lint_cmd, cwd=str(pkg_dir), env=pkg_env, capture_output=True, text=True, timeout=check_timeout)
                    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                    if proc.returncode != 0:
                        tail = combined.splitlines()[-8:]
                        if _is_missing_binary_failure(proc.returncode, combined, pkg_dir, repo):
                            warnings.append({
                                "gate": "G8_LINT_UNAVAILABLE",
                                "file": f"{rel_dir}: {pm} run lint",
                                "message": f"Lint script '{pm} run lint' in '{rel_dir}' could not run because dependencies/linter binary are not installed.",
                            })
                        else:
                            errors.append({
                                "gate": "G8_REPO_CHECK_FAILED",
                                "file": f"{rel_dir}: {pm} run lint",
                                "message": f"Repo lint script '{pm} run lint' in '{rel_dir}' failed (exit {proc.returncode}).",
                                "leftovers": tail,
                            })
                    else:
                        notes.append(f"lint passed: {pm} run lint ({rel_dir})")
                except subprocess.TimeoutExpired as exc:
                    errors.append({
                        "gate": "G8_REPO_CHECK_TIMEOUT",
                        "file": f"{rel_dir}: {pm} run lint",
                        "message": f"Repo lint script '{pm} run lint' in '{rel_dir}' timed out after {exc.timeout}s.",
                    })
                except Exception as exc:
                    warnings.append({
                        "gate": "G8_LINT_UNAVAILABLE",
                        "file": f"{rel_dir}: {pm} run lint",
                        "message": f"Lint script '{pm} run lint' in '{rel_dir}' could not execute: {exc}",
                    })

        # 3. Typecheck: Svelte check/svelte-check, package.json typecheck/type-check, vue-tsc/tsc (Project References aware)
        if rel_dir == "." and skip_root_typecheck:
            notes.append("skipped root aggregate typecheck (covered by touched monorepo sub-package typecheck scripts)")
            continue

        tsconfig = pkg_dir / "tsconfig.json"
        typecheck_done = False
        if is_svelte_pkg and isinstance(scripts.get("check"), str) and "svelte-check" in scripts["check"]:
            tc_script_candidates: Tuple[str, ...] = ("check", "typecheck", "type-check")
        elif is_svelte_pkg:
            tc_script_candidates = ("typecheck", "type-check", "check")
        else:
            tc_script_candidates = ("typecheck", "type-check")

        tc_script_name = next(
            (name for name in tc_script_candidates if isinstance(scripts.get(name), str) and scripts[name].strip()),
            None,
        )
        if tc_script_name is not None:
            tc_script_val = str(scripts.get(tc_script_name, ""))
            tc_cmd = [pm_bin, "run", tc_script_name]
            try:
                proc = subprocess.run(tc_cmd, cwd=str(pkg_dir), env=pkg_env, capture_output=True, text=True, timeout=check_timeout)
                combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                if proc.returncode == 0:
                    root_ts_data = parse_jsonc_file(tsconfig) if tsconfig.is_file() else {}
                    if (
                        tsconfig.is_file()
                        and _is_bare_tsc_noemit_script(tc_script_val, root_ts_data)
                        and _is_pure_solution_tsconfig(root_ts_data)
                    ):
                        notes.append(
                            f"PM-028 guard: '{pm} run {tc_script_name}' ran bare tsc on pure Project References "
                            f"solution tsconfig in '{rel_dir}'; expanding references[].path targets"
                        )
                        typecheck_done = False
                    else:
                        typecheck_done = True
                        notes.append(f"typecheck passed via '{pm} run {tc_script_name}' in '{rel_dir}'")
                elif _is_missing_binary_failure(proc.returncode, combined, pkg_dir, repo):
                    typecheck_done = True
                    warnings.append({
                        "gate": "G8_TYPECHECK_UNAVAILABLE",
                        "file": f"{rel_dir}: {pm} run {tc_script_name}",
                        "message": f"Typecheck script '{pm} run {tc_script_name}' in '{rel_dir}' could not run (compiler binary missing; typecheck NOT executed).",
                    })
                else:
                    typecheck_done = True
                    errors.append({
                        "gate": "G8_TYPECHECK_FAILED",
                        "file": f"{rel_dir}: {pm} run {tc_script_name}",
                        "message": f"Typecheck script '{pm} run {tc_script_name}' failed in '{rel_dir}' (exit {proc.returncode}).",
                        "leftovers": combined.splitlines()[-10:],
                    })
            except subprocess.TimeoutExpired as exc:
                typecheck_done = True
                errors.append({
                    "gate": "G8_REPO_CHECK_TIMEOUT",
                    "file": f"{rel_dir}: {pm} run {tc_script_name}",
                    "message": f"Typecheck script '{pm} run {tc_script_name}' in '{rel_dir}' timed out after {exc.timeout}s.",
                })
            except Exception as exc:
                typecheck_done = True
                warnings.append({
                    "gate": "G8_TYPECHECK_UNAVAILABLE",
                    "file": f"{rel_dir}: {pm} run {tc_script_name}",
                    "message": f"Typecheck script '{pm} run {tc_script_name}' errored in '{rel_dir}': {exc}",
                })

        if not typecheck_done and is_svelte_pkg:
            svelte_check_bin = resolve_js_bin("svelte-check", pkg_dir, repo, pkg_env)
            if svelte_check_bin:
                sc_cmd = [svelte_check_bin, "--tsconfig", "./tsconfig.json"] if tsconfig.is_file() else [svelte_check_bin]
                try:
                    proc = subprocess.run(sc_cmd, cwd=str(pkg_dir), env=pkg_env, capture_output=True, text=True, timeout=check_timeout)
                    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                    if proc.returncode != 0:
                        errors.append({
                            "gate": "G8_TYPECHECK_FAILED",
                            "file": f"{rel_dir}: svelte-check {' '.join(sc_cmd[1:])}".strip(),
                            "message": f"svelte-check typecheck failed in '{rel_dir}' (exit {proc.returncode}).",
                            "leftovers": combined.splitlines()[-10:],
                        })
                    else:
                        notes.append(f"typecheck passed (svelte-check) in '{rel_dir}'")
                    typecheck_done = True
                except subprocess.TimeoutExpired as exc:
                    typecheck_done = True
                    errors.append({
                        "gate": "G8_REPO_CHECK_TIMEOUT",
                        "file": f"{rel_dir}: svelte-check",
                        "message": f"svelte-check in '{rel_dir}' timed out after {exc.timeout}s.",
                    })
                except Exception as exc:
                    typecheck_done = True
                    warnings.append({
                        "gate": "G8_TYPECHECK_UNAVAILABLE",
                        "file": f"{rel_dir}: svelte-check",
                        "message": f"svelte-check failed to execute in '{rel_dir}': {exc}",
                    })
            elif not tsconfig.is_file():
                warnings.append({
                    "gate": "G8_TYPECHECK_UNAVAILABLE",
                    "file": f"{rel_dir}: svelte-check",
                    "message": f"Svelte project detected in '{rel_dir}' but svelte-check is not installed; typecheck was NOT executed.",
                })
                typecheck_done = True

        if not typecheck_done and tsconfig.is_file():
            is_vue_pkg = (
                "vue" in pkg_deps
                or "nuxt" in pkg_deps
                or "vue-tsc" in pkg_deps
                or (rel_dir == "." and "vue" in repo_tags)
                or any(
                    f.endswith(".vue") and (rel_dir == "." or f.startswith(rel_dir.rstrip("/") + "/"))
                    for f in changed_files
                )
            )
            tc_bin: Optional[str] = None
            tc_tool_name = "tsc"
            vue_fell_back_to_tsc = False
            svelte_fell_back_to_tsc = False

            if is_vue_pkg:
                vue_tsc_bin = resolve_js_bin("vue-tsc", pkg_dir, repo, pkg_env)
                if vue_tsc_bin:
                    tc_bin = vue_tsc_bin
                    tc_tool_name = "vue-tsc"
                else:
                    tsc_fallback = resolve_js_bin("tsc", pkg_dir, repo, pkg_env)
                    if tsc_fallback:
                        tc_bin = tsc_fallback
                        tc_tool_name = "tsc"
                        vue_fell_back_to_tsc = True
            else:
                tc_bin = resolve_js_bin("tsc", pkg_dir, repo, pkg_env)
                if tc_bin and is_svelte_pkg:
                    svelte_fell_back_to_tsc = True

            if tc_bin is None:
                expected = "vue-tsc / tsc" if is_vue_pkg else ("svelte-check / tsc" if is_svelte_pkg else "tsc")
                warnings.append({
                    "gate": "G8_TYPECHECK_UNAVAILABLE",
                    "file": f"{rel_dir}: tsconfig.json",
                    "message": f"tsconfig.json found in '{rel_dir}' but {expected} is not installed; typecheck was NOT executed.",
                })
                continue

            if vue_fell_back_to_tsc:
                warnings.append({
                    "gate": "G8_TYPECHECK_UNAVAILABLE",
                    "file": f"{rel_dir}: tsconfig.json",
                    "message": f"Vue project detected in '{rel_dir}' without 'vue-tsc'; fell back to plain 'tsc' which skips .vue SFC template typecheck.",
                })
            if svelte_fell_back_to_tsc:
                warnings.append({
                    "gate": "G8_TYPECHECK_UNAVAILABLE",
                    "file": f"{rel_dir}: tsconfig.json",
                    "message": f"Svelte project detected in '{rel_dir}' without 'svelte-check'; fell back to plain 'tsc' which skips .svelte component template typecheck.",
                })

            cfg_data = parse_jsonc_file(tsconfig)
            refs = cfg_data.get("references")
            has_refs = isinstance(refs, list) and len(refs) > 0
            tc_cmds: List[List[str]] = []
            if has_refs:
                ref_targets = _resolve_tsconfig_reference_targets(tsconfig, max_depth=1)
                for ref_cfg in ref_targets:
                    ref_rel = os.path.relpath(str(ref_cfg), str(pkg_dir)).replace("\\", "/")
                    tc_cmds.append([tc_bin, "--noEmit", "-p", ref_rel])
            else:
                tc_cmds.append([tc_bin, "--noEmit"])

            for cmd in tc_cmds:
                try:
                    proc = subprocess.run(cmd, cwd=str(pkg_dir), env=pkg_env, capture_output=True, text=True, timeout=check_timeout)
                    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                    if proc.returncode != 0 and "TS5053" in combined and "composite" in combined.lower() and "-p" in cmd:
                        retry_cmd = [cmd[0], "--noEmit", "--composite", "false", "--incremental", "false", *cmd[2:]]
                        proc = subprocess.run(retry_cmd, cwd=str(pkg_dir), env=pkg_env, capture_output=True, text=True, timeout=check_timeout)
                        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                        cmd = retry_cmd
                    if proc.returncode != 0:
                        tail = combined.splitlines()[-10:]
                        errors.append({
                            "gate": "G8_TYPECHECK_FAILED",
                            "file": f"{rel_dir}: {tc_tool_name} {' '.join(cmd[1:])}",
                            "message": f"{tc_tool_name} typecheck failed in '{rel_dir}' (exit {proc.returncode}).",
                            "leftovers": tail,
                        })
                    else:
                        notes.append(f"typecheck passed ({tc_tool_name} {' '.join(cmd[1:])}) in '{rel_dir}'")
                except subprocess.TimeoutExpired as exc:
                    errors.append({
                        "gate": "G8_REPO_CHECK_TIMEOUT",
                        "file": f"{rel_dir}: {tc_tool_name} {' '.join(cmd[1:])}",
                        "message": f"{tc_tool_name} typecheck in '{rel_dir}' timed out after {exc.timeout}s.",
                    })
                except Exception as exc:
                    warnings.append({
                        "gate": "G8_TYPECHECK_UNAVAILABLE",
                        "file": f"{rel_dir}: {tc_tool_name} {' '.join(cmd[1:])}",
                        "message": f"{tc_tool_name} failed to execute in '{rel_dir}': {exc}",
                    })

    return errors, warnings, notes
