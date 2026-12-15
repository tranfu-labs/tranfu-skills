#!/usr/bin/env python3
"""Aggregate per-persona independent blind-review JSONs into one standard review.json.

Supports the 1-Persona = 1-Fresh-Parallel-Subagent protocol so personas never
contaminate each other in a shared context window. Output is directly compatible
with `check_blind_gate.py` and `render_dashboard.py`.

Zero external dependencies (Python 3 standard library only).

Usage:
  python3 aggregate_reviews.py --inputs p1.json p2.json p3.json p4.json --out v1_review.json
"""
import argparse
import json
import sys
from pathlib import Path


def dedup_str_list(items: list) -> list:
    out = []
    seen = set()
    for x in items:
        s = str(x).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Aggregate independent per-persona blind review JSONs")
    ap.add_argument("--inputs", nargs="+", required=True, help="List of per-persona review JSON files")
    ap.add_argument("--out", required=True, help="Output aggregated review.json path")
    ap.add_argument("--min-ssr", type=float, default=3.30, help="Auto-verdict SSR threshold (default: 3.30)")
    ap.add_argument("--min-retention", type=float, default=75.0, help="Auto-verdict accept/retention %% (default: 75.0)")
    args = ap.parse_args()

    personas = []
    hard_fails = []
    hallucinations = []
    continuity_slips = []
    framing_issues = []
    top_fixes = []
    ab_votes = {"A": 0, "B": 0, "tie": 0}
    ab_reasons = []
    has_ab = False

    for inp in args.inputs:
        p = Path(inp)
        data = json.loads(p.read_text(encoding="utf-8"))
        pid = str(data.get("id") or p.stem)
        personas.append({
            "id": pid,
            "name": str(data.get("name") or pid),
            "tag": str(data.get("tag") or ""),
            "ssr_score": round(float(data.get("ssr_score", 0.0)), 2),
            "final_state": str(data.get("final_state", "reject")).lower(),
            "skipped_segments": data.get("skipped_segments") or [],
            "segments": data.get("segments") or [],
            "summary_critique": str(data.get("summary_critique") or ""),
        })

        fc = str(data.get("framing_check") or "").strip()
        if fc and "misaligned" in fc.lower():
            framing_issues.append(f"[{pid}] {fc}")

        hard_fails.extend(data.get("hard_constraint_failures") or [])
        hallucinations.extend(data.get("hallucinations") or [])
        continuity_slips.extend(data.get("continuity_slips") or [])

        for tf in data.get("top_fixes") or []:
            if isinstance(tf, dict):
                tf_copy = dict(tf)
                tf_copy["source"] = pid
                top_fixes.append(tf_copy)
            elif tf:
                top_fixes.append({"location": pid, "issue": str(tf), "suggestion": ""})

        vote = str(data.get("ab_vote") or "").strip()
        if vote in ("A", "B", "tie", "TIE"):
            has_ab = True
            vk = "tie" if vote.lower() == "tie" else vote
            ab_votes[vk] += 1
            reason = str(data.get("ab_reason") or "").strip()
            if reason:
                ab_reasons.append(f"{pid}({vk}): {reason}")

    hard_fails = dedup_str_list(hard_fails)
    hallucinations = dedup_str_list(hallucinations)
    continuity_slips = dedup_str_list(continuity_slips)

    scores = [p["ssr_score"] for p in personas]
    mean_ssr = round(sum(scores) / len(scores), 2) if scores else 0.0
    accepted = sum(1 for p in personas if p["final_state"] not in ("drop", "skip", "reject", "friction"))
    ret_pct = round(100.0 * accepted / len(personas), 1) if personas else 0.0

    passed = (
        not framing_issues
        and not hard_fails
        and not hallucinations
        and not continuity_slips
        and mean_ssr >= args.min_ssr
        and ret_pct >= args.min_retention
    )

    out_obj = {
        "artifact_sha256": "",
        "verdict": "PASS" if passed else "FAIL",
        "framing_check": " | ".join(framing_issues) if framing_issues else "aligned",
        "hard_constraint_failures": hard_fails,
        "hallucinations": hallucinations,
        "continuity_slips": continuity_slips,
        "personas": personas,
        "top_fixes": top_fixes[:5],
    }

    if has_ab:
        if ab_votes["A"] > ab_votes["B"]:
            winner = "A"
        elif ab_votes["B"] > ab_votes["A"]:
            winner = "B"
        else:
            winner = "tie"
        out_obj["ab_comparison"] = {
            "winner": winner,
            "votes": ab_votes,
            "rationale": "；".join(ab_reasons),
        }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"AGGREGATE: OK — personas={len(personas)}, SSR={mean_ssr}, "
        f"accept={ret_pct}%, verdict={out_obj['verdict']} -> {out_path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
