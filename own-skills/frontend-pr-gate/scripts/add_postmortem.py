#!/usr/bin/env python3
"""Evolution Flywheel CLI: register a new structured postmortem into postmortems/index.json & cases/."""
import argparse
import json
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
INDEX_PATH = SKILL_ROOT / "postmortems" / "index.json"


def main():
    ap = argparse.ArgumentParser(description="Add a new postmortem case card and update index.json.")
    ap.add_argument("--id", required=True, help="Case ID, e.g. PM-014-short-slug")
    ap.add_argument("--domain", required=True, choices=["side-effects", "async-resilience", "i18n-routing", "build-cache-assets", "testing", "state-ui"])
    ap.add_argument("--severity", required=True, choices=["P0", "P1", "P2"])
    ap.add_argument("--one-liner", required=True, help="Concise 1-sentence lesson")
    ap.add_argument("--file-globs", nargs="*", default=[], help="File glob patterns that trigger recall")
    ap.add_argument("--diff-patterns", nargs="*", default=[], help="Regex patterns on git diff that trigger recall")
    ap.add_argument("--keywords", nargs="*", default=[], help="Keywords that trigger recall")
    ap.add_argument("--l1-check", default="", help="Corresponding L1 gate or test guardrail")
    ap.add_argument("--body-file", required=True, help="Markdown file with full case card content")
    args = ap.parse_args()

    doc_rel = f"cases/{args.domain}/{args.id}.md"
    doc_abs = SKILL_ROOT / "postmortems" / doc_rel
    doc_abs.parent.mkdir(parents=True, exist_ok=True)
    doc_abs.write_text(Path(args.body_file).read_text(encoding="utf-8"), encoding="utf-8")

    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    cases = [c for c in index.get("cases", []) if c["id"] != args.id]
    cases.append({
        "id": args.id,
        "domain": args.domain,
        "severity": args.severity,
        "one_liner": args.one_liner,
        "file_globs": args.file_globs,
        "diff_patterns": args.diff_patterns,
        "keywords": args.keywords,
        "l1_check": args.l1_check,
        "doc": doc_rel,
    })
    index["cases"] = sorted(cases, key=lambda c: c["id"])
    INDEX_PATH.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"REGISTERED {args.id} -> {doc_abs} (total cases: {len(index['cases'])})")


if __name__ == "__main__":
    main()
