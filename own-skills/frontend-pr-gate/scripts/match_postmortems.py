#!/usr/bin/env python3
"""Progressive-disclosure postmortem matcher.

Reads ONLY postmortems/index.json and scores cases against a git diff range
(or explicit keywords/files) so token usage stays O(1) even with 500+ cases.
"""
import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
INDEX_PATH = SKILL_ROOT / "postmortems" / "index.json"


def get_diff_context(repo: Path, base: str, head: str):
    names_cmd = ["git", "-C", str(repo), "diff", "--name-only", f"{base}..{head}"]
    diff_cmd = ["git", "-C", str(repo), "diff", f"{base}..{head}", "--", ".", ":!*.svg", ":!*.webp", ":!*.png", ":!*.gif", ":!*.lock", ":!package-lock.json"]
    files = subprocess.check_output(names_cmd, text=True, errors="replace").splitlines()
    diff_text = subprocess.check_output(diff_cmd, text=True, errors="replace")
    return files, diff_text


def score_case(case: dict, files: list[str], diff_text: str, extra_keywords: list[str]):
    score = 0
    reasons = []

    for glob in case.get("file_globs", []):
        matched_files = [f for f in files if fnmatch.fnmatch(f, glob) or glob in f]
        if matched_files:
            score += 3
            reasons.append(f"file:{glob} ({matched_files[0]})")

    for pat in case.get("diff_patterns", []):
        try:
            if re.search(pat, diff_text, re.MULTILINE):
                score += 4
                reasons.append(f"diff:/{pat}/")
        except re.error:
            pass

    lower_blob = (diff_text + "\n" + " ".join(files) + "\n" + " ".join(extra_keywords)).lower()
    kw_hits = [kw for kw in case.get("keywords", []) if kw.lower() in lower_blob]
    if kw_hits:
        score += min(4, len(kw_hits) * 2)
        reasons.append(f"kw:{','.join(kw_hits[:3])}")

    if case.get("severity") == "P0" and score > 0:
        score += 1

    return score, reasons


def match_cases(repo: Path | None, base: str, head: str, keywords: list[str], top_k: int):
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    files, diff_text = ([], "")
    if repo is not None:
        files, diff_text = get_diff_context(repo, base, head)

    scored = []
    for case in index.get("cases", []):
        s, reasons = score_case(case, files, diff_text, keywords)
        if s > 0:
            scored.append({
                "id": case["id"],
                "severity": case["severity"],
                "domain": case["domain"],
                "score": s,
                "one_liner": case["one_liner"],
                "l1_check": case.get("l1_check", ""),
                "doc_path": str((SKILL_ROOT / "postmortems" / case["doc"]).resolve()),
                "reasons": reasons[:4],
            })

    scored.sort(key=lambda x: (-x["score"], x["severity"], x["id"]))
    return scored[:top_k]


def main():
    ap = argparse.ArgumentParser(description="Match relevant historical postmortems against git diff or keywords.")
    ap.add_argument("--repo", default=".", help="Git repository path")
    ap.add_argument("--base", default="origin/main", help="Base git ref")
    ap.add_argument("--head", default="HEAD", help="Head git ref")
    ap.add_argument("--keywords", nargs="*", default=[], help="Optional extra keywords for pre-coding lookup")
    ap.add_argument("--no-git", action="store_true", help="Match using only --keywords (before editing)")
    ap.add_argument("--top", type=int, default=5, help="Max cases to return")
    ap.add_argument("--json", action="store_true", help="Output compact JSON")
    args = ap.parse_args()

    repo = None if args.no_git else Path(args.repo).resolve()
    hits = match_cases(repo, args.base, args.head, args.keywords, args.top)

    if args.json:
        print(json.dumps({"matched_count": len(hits), "matches": hits}, indent=2, ensure_ascii=False))
        return

    if not hits:
        print("POSTMORTEM MATCH: 0 relevant historical cases matched.")
        return

    print(f"POSTMORTEM MATCH: Top {len(hits)} relevant historical cases (read ONLY these docs if needed):")
    for h in hits:
        print(f"  [{h['severity']}] {h['id']} (score={h['score']}, {h['domain']}): {h['one_liner']}")
        print(f"      reasons: {'; '.join(h['reasons'])}")
        print(f"      doc: {h['doc_path']}")


if __name__ == "__main__":
    main()
