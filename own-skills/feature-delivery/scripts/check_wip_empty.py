#!/usr/bin/env python3
"""PR gate: ensure temporary product scaffolding in docs/wip/ is cleaned up.

Only root `docs/wip/.gitkeep` (and `.DS_Store`) are ignored; any `.md` file
including `README.md` or nested files triggers a hard failure with a
ready-to-copy convergence prompt for the local coding agent.
"""

from __future__ import annotations

import argparse
import pathlib
import sys


def find_wip_files(wip_dir: pathlib.Path) -> list[pathlib.Path]:
    if not wip_dir.exists():
        return []
    found: list[pathlib.Path] = []
    for p in sorted(wip_dir.rglob("*")):
        if not p.is_file():
            continue
        if p.name == ".DS_Store":
            continue
        # Only exempt root-level docs/wip/.gitkeep (never README.md or nested files)
        if p == wip_dir / ".gitkeep":
            continue
        found.append(p)
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify docs/wip/ is empty before merging a PR.")
    ap.add_argument("--repo", default=".", help="Path to git repository root")
    ap.add_argument("--wip-dir", default="docs/wip", help="Relative path to WIP scaffolding directory")
    ap.add_argument(
        "--allow-wip",
        action="store_true",
        help="CI-only exemption for Draft PR or PRs carrying the `wip-keep` label",
    )
    args = ap.parse_args()

    repo_root = pathlib.Path(args.repo).resolve()
    wip_path = repo_root / args.wip_dir
    files = find_wip_files(wip_path)

    if not files:
        print(f"WIP_GATE_PASS: `{args.wip_dir}` is clean (0 leftover scaffolding files).")
        return 0

    rels = [str(f.relative_to(repo_root)) for f in files]
    if args.allow_wip:
        print(f"WIP_GATE_EXEMPT (CI Draft/wip-keep): {len(rels)} file(s) retained: {', '.join(rels)}")
        return 0

    file_list = ", ".join(rels)
    print(f"WIP_GATE_FAIL: `{args.wip_dir}` still contains {len(rels)} scaffolding file(s): {file_list}\n")
    print("----- 复制下方提示词发给本地 Agent 一键收敛 -----")
    print(
        f"检测到施工期产品文档 `{args.wip_dir}` 尚未清空（文件：{file_list}）。请执行完工收敛：\n"
        f"1. 逐条核对上述文档中的业务边界、状态机与显示规则是否已全部沉入正式代码与单测（有缺漏先补单测）；\n"
        f"2. 仅将代码无法自证的核心红线或业务口径（1–3 条）提纯回对应模块的 AGENTS.md（严控 <=60 行，删旧补新）；\n"
        f"3. 删除 `{args.wip_dir}` 下已完工的临时文档（Git 历史自动保留），跑通本地测试后重新推送。"
    )
    print("-------------------------------------------------")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
