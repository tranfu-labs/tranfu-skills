#!/usr/bin/env python3
"""Deterministic hard-gate verifier for AGENTS.md governance baselines.

Checks:
1. Line count limits: root AGENTS.md <= 100 lines, module AGENTS.md <= 60 lines.
2. Backtick path existence: every concrete repo/module file or directory path
   referenced in backticks must exist on disk (no dead paths or hallucinations).
3. package.json script checks: every `pnpm <script>` or `npm run <script>`
   referenced in AGENTS.md must exist in the corresponding package.json (if any).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

BACKTICK_RE = re.compile(r"`([^`\n]+)`")
SCRIPT_CMD_RE = re.compile(r"\b(?:pnpm(?:\s+--dir\s+([^\s`]+))?\s+(?:run\s+)?|npm\s+run\s+)([a-zA-Z][a-zA-Z0-9:_-]*)")

BUILTIN_PNPM_CMDS = {
    "install", "add", "remove", "update", "dlx", "exec", "create",
    "init", "run", "test", "start", "pack", "publish", "store",
    "audit", "why", "list", "ls", "outdated", "prune", "rebuild",
    "env", "config", "patch", "help", "-v", "--version",
}

FILE_EXTS = {
    ".md", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".py",
    ".rs", ".json", ".jsonc", ".yml", ".yaml", ".toml", ".css", ".scss",
    ".html", ".sql", ".sh", ".dockerfile",
}

KNOWN_EXACT_NAMES = {"Dockerfile", "Makefile", "Caddyfile", ".dockerignore", ".gitignore"}


def is_candidate_path(token: str) -> bool:
    """Return True if a backtick token looks like a concrete file/dir path."""
    t = token.strip()
    if not t or " " in t or "://" in t or t.startswith("http") or t.startswith("--"):
        return False
    # Ignore placeholders, globs, URLs, API routes, env vars, CLI flags, symbols
    if any(ch in t for ch in ("<", ">", "*", "?", "{", "}", "|", "=", "$", "@")):
        return False
    if t.startswith("/") or t.startswith("~"):
        return False
    if t.endswith("()"):
        return False
    if t in KNOWN_EXACT_NAMES:
        return True
    if "/" in t:
        # Exclude pure slash-separated labels like "DROP/ALTER/TRUNCATE" or "Schema/迁移"
        if re.search(r"[^\x00-\x7F]", t):
            return False
        parts = [p for p in t.split("/") if p]
        # Exclude illustrative placeholders like features/A/, features/B/, prompts/vN.md
        if any(p in {"A", "B", "X", "Y", "N", "vN.md"} for p in parts):
            return False
        if parts and all(p.isupper() for p in parts):
            return False
        # Exclude non-path prose like "v1/v2" or "a/b" unless it has a file ext or trailing slash or starts with known root/dir
        last = parts[-1] if parts else ""
        if t.endswith("/"):
            return True
        if "." in last and any(last.lower().endswith(ext) for ext in FILE_EXTS):
            return True
        if parts and parts[0] in {"src", "web", "server", "docs", "tests", "scripts", "internal", "packages", "apps", "lib", "cmd", "pkg", ".agents", ".github", "deploy", "tools", "native", "eslint-rules"}:
            return True
        return False
    # Bare filename with known extension (e.g. boards.go, package.json, AGENTS.md)
    if "." in t and any(t.lower().endswith(ext) for ext in FILE_EXTS):
        # Ignore dotted property chains like a.b.ts? No, keep real filenames with <=2 dots
        if t.count(".") <= 2 and not t.startswith("."):
            return True
    return False


def path_exists(token: str, doc_dir: pathlib.Path, repo_root: pathlib.Path) -> bool:
    clean = token.rstrip("/")
    if (doc_dir / clean).exists() or (repo_root / clean).exists():
        return True
    if "/" not in clean:
        for base in (doc_dir, repo_root):
            for match in base.rglob(clean):
                if not any(part in {"node_modules", ".git", "dist", "out", "target"} for part in match.parts):
                    return True
    else:
        cur = doc_dir
        while True:
            if (cur / clean).exists():
                return True
            if cur == repo_root or cur.parent == cur:
                break
            cur = cur.parent
        # Also allow sub-relative path under repo_root (e.g. views/confirmWithdrawal.ts)
        for match in repo_root.rglob(clean):
            if not any(part in {"node_modules", ".git", "dist", "out", "target"} for part in match.parts):
                return True
    return False


def load_pkg_scripts(pkg_dir: pathlib.Path) -> set[str] | None:
    pkg = pkg_dir / "package.json"
    if not pkg.exists():
        return None
    try:
        data = json.loads(pkg.read_text(encoding="utf-8"))
        return set((data.get("scripts") or {}).keys())
    except Exception:
        return None


def verify_doc(doc: pathlib.Path, repo_root: pathlib.Path, root_limit: int, mod_limit: int) -> list[str]:
    errors: list[str] = []
    rel = doc.relative_to(repo_root)
    is_root = doc.parent == repo_root
    limit = root_limit if is_root else mod_limit

    text = doc.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) > limit:
        errors.append(f"{rel}: {len(lines)} lines exceeds limit <= {limit}")

    checked_paths = 0
    for m in BACKTICK_RE.finditer(text):
        token = m.group(1).strip()
        if is_candidate_path(token):
            checked_paths += 1
            if not path_exists(token, doc.parent, repo_root):
                errors.append(f"{rel}: missing path `{token}`")

    # Verify pnpm/npm scripts mentioned in backticks or fenced blocks
    root_scripts = load_pkg_scripts(repo_root)
    for m in SCRIPT_CMD_RE.finditer(text):
        sub_dir, script_name = m.group(1), m.group(2)
        if script_name in BUILTIN_PNPM_CMDS:
            continue
        target_dir = (repo_root / sub_dir) if sub_dir else repo_root
        scripts = load_pkg_scripts(target_dir) if sub_dir else root_scripts
        if scripts is not None and script_name not in scripts:
            errors.append(f"{rel}: unknown package.json script `{script_name}` in {target_dir.relative_to(repo_root) if sub_dir else '.'}")

    status = "OK" if not errors else "FAIL"
    print(f"[{status}] {rel} — {len(lines)}/{limit} lines, {checked_paths} paths checked")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify AGENTS.md governance baselines.")
    ap.add_argument("--repo", default=".", help="Path to git repository root")
    ap.add_argument("--root-limit", type=int, default=100)
    ap.add_argument("--module-limit", type=int, default=60)
    ap.add_argument("files", nargs="*", help="Specific AGENTS.md files to check (default: auto-discover)")
    args = ap.parse_args()

    repo_root = pathlib.Path(args.repo).resolve()
    if args.files:
        docs = [repo_root / f if not pathlib.Path(f).is_absolute() else pathlib.Path(f) for f in args.files]
    else:
        docs = sorted(
            p for p in repo_root.rglob("AGENTS.md")
            if not any(part in {"node_modules", ".git", "target", "dist", "out", "build", ".next", "storybook-static"} for part in p.parts)
        )

    if not docs:
        print(f"ERROR: no AGENTS.md found under {repo_root}", file=sys.stderr)
        return 1

    all_errors: list[str] = []
    for doc in docs:
        if not doc.exists():
            all_errors.append(f"Missing file: {doc}")
            continue
        all_errors.extend(verify_doc(doc, repo_root, args.root_limit, args.module_limit))

    if all_errors:
        print("\nHARD_GATE_FAIL:")
        for e in all_errors:
            print(f"  - {e}")
        return 1

    print(f"\nHARD_GATE_PASS: {len(docs)} AGENTS.md file(s) verified with 0 errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
