#!/usr/bin/env python3
"""Aggregate per-persona independent blind-review JSONs into one standard review.json.

Supports the 1-Persona = 1-Fresh-Parallel-Subagent protocol so personas never
contaminate each other in a shared context window. Output is directly compatible
with `check_blind_gate.py` and `render_dashboard.py`.

Includes cross-round consistency guards (`--prev-review`) to prevent silent
dropping of core personas or multi-segment evaluations across rounds.

Zero external dependencies (Python 3 standard library only).

Usage:
  python3 aggregate_reviews.py --inputs p1.json p2.json p3.json p4.json --out v1_review.json
  python3 aggregate_reviews.py --inputs p1.json p2.json p3.json p4.json --prev-review v0_review.json --out v1_review.json
"""
import argparse
import json
import math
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


def extract_personas(obj: dict) -> list[dict]:
    """Extract persona list from a review.json (also tolerating nested candidates)."""
    if isinstance(obj.get("personas"), list) and obj["personas"]:
        return obj["personas"]
    cands = obj.get("candidates")
    if isinstance(cands, list) and cands and isinstance(cands[0], dict):
        return cands[0].get("personas") or []
    if isinstance(cands, dict) and cands:
        first = next(iter(cands.values()))
        if isinstance(first, dict):
            return first.get("personas") or []
    return []


def check_consistency(prev_path: Path, current_personas: list[dict], allow_drift: bool) -> list[str]:
    if not prev_path.exists():
        return [f"Previous review file not found: {prev_path}"]
    prev_data = json.loads(prev_path.read_text(encoding="utf-8"))
    prev_personas = extract_personas(prev_data)
    if not prev_personas:
        return []

    issues = []
    prev_ids = {str(p.get("id") or "") for p in prev_personas if p.get("id")}
    curr_ids = {str(p.get("id") or "") for p in current_personas if p.get("id")}
    missing_ids = sorted(prev_ids - curr_ids)
    if missing_ids:
        issues.append(
            f"Core persona drop detected (monotonic expansion violated): missing {missing_ids} from {prev_path.name}"
        )

    prev_had_segments = any(len(p.get("segments") or []) >= 2 for p in prev_personas)
    curr_has_segments = any(len(p.get("segments") or []) >= 2 for p in current_personas)
    if prev_had_segments and not curr_has_segments:
        issues.append(
            f"Segment schema drift detected: {prev_path.name} had multi-segment reviews (e.g. S1..Sn), "
            f"but current round dropped all segments to empty/single."
        )

    if issues and allow_drift:
        for msg in issues:
            print(f"[WARN] (allowed via --allow-schema-drift) {msg}", file=sys.stderr)
        return []
    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="Aggregate independent per-persona blind review JSONs")
    ap.add_argument("--inputs", nargs="+", required=True, help="List of per-persona review JSON files")
    ap.add_argument("--out", required=True, help="Output aggregated review.json path")
    ap.add_argument("--prev-review", help="Optional previous round review.json to lock core personas & segment schema")
    ap.add_argument("--allow-schema-drift", action="store_true", help="Warn instead of failing on cross-round schema drift")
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
        raw_score = data.get("ssr_score")
        if raw_score is None:
            raw_score = data.get("ssr_mean") if data.get("ssr_mean") is not None else data.get("score")
        raw_score = float(raw_score if raw_score is not None else 0.0)
        if not math.isfinite(raw_score) or raw_score < 1.0 or raw_score > 5.0:
            print(f"ERROR: Invalid ssr_score={raw_score} in {p} (must be finite float in [1.0, 5.0])", file=sys.stderr)
            return 2

        raw_state = data.get("final_state") or data.get("state") or data.get("status")
        if not raw_state or not str(raw_state).strip():
            print(f"ERROR: Missing final_state in {p} (must be one of accept/friction/reject)", file=sys.stderr)
            return 2

        critique = str(
            data.get("summary_critique")
            or data.get("overall_reaction")
            or data.get("overall_comment")
            or data.get("critique")
            or data.get("comment")
            or ""
        ).strip()
        if not critique:
            print(f"ERROR: Empty summary_critique in {p} (subagent must provide natural-language critique)", file=sys.stderr)
            return 2

        personas.append({
            "id": pid,
            "name": str(data.get("name") or pid),
            "tag": str(data.get("tag") or ""),
            "ssr_score": round(raw_score, 2),
            "final_state": str(raw_state).lower().strip(),
            "skipped_segments": data.get("skipped_segments") or [],
            "segments": data.get("segments") or [],
            "summary_critique": critique,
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

    if not personas:
        print("ERROR: No personas loaded from --inputs", file=sys.stderr)
        return 2

    if args.prev_review:
        drift_issues = check_consistency(Path(args.prev_review), personas, args.allow_schema_drift)
        if drift_issues:
            for msg in drift_issues:
                print(f"SCHEMA_DRIFT_ERROR: {msg}", file=sys.stderr)
            return 2

    hard_fails = dedup_str_list(hard_fails)
    hallucinations = dedup_str_list(hallucinations)
    continuity_slips = dedup_str_list(continuity_slips)
    defect_cnt = len(hard_fails) + len(hallucinations) + len(continuity_slips)

    scores = [p["ssr_score"] for p in personas]
    mean_ssr = round(sum(scores) / len(scores), 2) if scores else 0.0
    accepted = sum(1 for p in personas if p["final_state"] not in ("drop", "skip", "reject", "friction"))
    ret_pct = round(100.0 * accepted / len(personas), 1) if personas else 0.0

    passed = (
        not framing_issues
        and defect_cnt == 0
        and mean_ssr >= args.min_ssr
        and ret_pct >= args.min_retention
    )

    out_obj = {
        "artifact_sha256": "",
        "verdict": "PASS" if passed else "FAIL",
        "ssr_mean": mean_ssr,
        "accept_pct": ret_pct,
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
        f"accept={ret_pct}%, defects={defect_cnt}, verdict={out_obj['verdict']} -> {out_path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
