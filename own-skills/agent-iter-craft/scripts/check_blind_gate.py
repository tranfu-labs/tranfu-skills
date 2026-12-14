#!/usr/bin/env python3
"""Generic SHA-256 Tamper-Proof Blind-Review Gate (agent-iter-craft).

Verifies that a target artifact has a fresh, passing independent blind-review
receipt bound to the EXACT SHA-256 hash of the current artifact bytes.
If the artifact changes by even one byte after review, the gate fails.

Zero external dependencies (Python 3 standard library only).

Usage:
  # Stamp hash right after a fresh independent blind review:
  python3 check_blind_gate.py --artifact path/to/output.md --review path/to/review.json --stamp

  # Enforce gate before release / downstream pipeline:
  python3 check_blind_gate.py --artifact path/to/output.md --review path/to/review.json \
      --min-ssr 3.30 --min-retention 75 --min-personas 4
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def main() -> int:
    ap = argparse.ArgumentParser(description="SHA-256 bound blind-review hard gate")
    ap.add_argument("--artifact", required=True, help="Path to the artifact being gated")
    ap.add_argument("--review", required=True, help="Path to independent blind-review JSON receipt")
    ap.add_argument("--stamp", action="store_true", help="Stamp current artifact_sha256 into review JSON")
    ap.add_argument("--min-ssr", type=float, default=3.30, help="Minimum mean SSR score (default: 3.30)")
    ap.add_argument("--min-retention", type=float, default=75.0, help="Minimum end retention %% (default: 75.0)")
    ap.add_argument("--min-personas", type=int, default=4, help="Minimum evaluated personas (default: 4)")
    ap.add_argument("--max-mid-skips", type=int, default=None, help="Optional hard limit on total mid-piece skipped segments across personas")
    ap.add_argument("--json", action="store_true", help="Output machine-readable JSON summary")
    args = ap.parse_args()

    artifact_path = Path(args.artifact)
    review_path = Path(args.review)

    if not artifact_path.exists():
        print(f"BLIND-GATE: FAIL — missing artifact: {artifact_path}")
        return 1

    current_sha = compute_sha256(artifact_path)

    if not review_path.exists():
        print(f"BLIND-GATE: FAIL — missing review receipt: {review_path}")
        return 1

    try:
        rev = json.loads(review_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"BLIND-GATE: FAIL — invalid JSON in {review_path}: {exc}")
        return 1

    if args.stamp:
        rev["artifact_sha256"] = current_sha
        review_path.write_text(json.dumps(rev, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not args.json:
            print(f"Stamped {review_path} with artifact_sha256={current_sha}")

    fails = []

    # 1. SHA-256 binding check
    recorded_sha = rev.get("artifact_sha256")
    if recorded_sha != current_sha:
        fails.append(
            f"[hash] stale review receipt! receipt sha={recorded_sha!r} != current artifact sha={current_sha!r} "
            "(artifact changed after review; re-run independent blind subagent)"
        )

    # 2. Hard constraints, hallucinations, continuity slips
    for field, label in (
        ("hard_constraint_failures", "hard constraint failure"),
        ("hallucinations", "hallucination"),
        ("continuity_slips", "continuity slip"),
    ):
        items = rev.get(field) or []
        if items:
            fails.append(f"[{field}] {len(items)} unresolved {label}(s)")

    # 3. Personas SSR & retention
    personas = rev.get("personas") or []
    if len(personas) < args.min_personas:
        fails.append(f"[personas] only {len(personas)} persona(s) evaluated (< {args.min_personas} required)")

    scores = []
    retained = 0
    mid_skips = 0
    for p in personas:
        sc = p.get("ssr_score") if p.get("ssr_score") is not None else p.get("ssr_mean")
        if sc is not None:
            scores.append(float(sc))
        state = str(p.get("final_state", "drop")).lower()
        if state not in ("drop", "skip", "reject", "friction"):
            retained += 1
        skips = p.get("skipped_segments") or p.get("friction_steps") or []
        if isinstance(skips, list):
            mid_skips += len(skips)

    mean_ssr = round(sum(scores) / len(scores), 2) if scores else 0.0
    ret_pct = round(100.0 * retained / max(1, len(personas)), 1) if personas else 0.0

    if mean_ssr < args.min_ssr:
        fails.append(f"[ssr] mean SSR {mean_ssr} < {args.min_ssr} gate")
    if ret_pct < args.min_retention:
        fails.append(f"[retention] end retention {ret_pct}% < {args.min_retention}% gate")
    if args.max_mid_skips is not None and mid_skips > args.max_mid_skips:
        fails.append(f"[mid_skips] {mid_skips} mid-piece skipped segment(s) > {args.max_mid_skips} gate")

    # 4. Explicit verdict
    verdict = str(rev.get("verdict", "")).upper()
    if verdict != "PASS":
        fails.append(f"[verdict] verdict is {verdict!r} (must be 'PASS')")

    result = {
        "status": "PASS" if not fails else "FAIL",
        "artifact": str(artifact_path),
        "artifact_sha256": current_sha,
        "personas": len(personas),
        "mean_ssr": mean_ssr,
        "retention_pct": ret_pct,
        "mid_skips": mid_skips,
        "fails": fails,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if fails:
            print(f"BLIND-GATE: FAIL ({len(fails)} issue(s))")
            for f in fails:
                print(f"  - {f}")
        else:
            warn = f", WARN mid_skips={mid_skips}" if mid_skips > 0 else ""
            print(
                f"BLIND-GATE: PASS — sha={current_sha}, personas={len(personas)}, "
                f"SSR={mean_ssr}, retention={ret_pct}%{warn}"
            )

    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
