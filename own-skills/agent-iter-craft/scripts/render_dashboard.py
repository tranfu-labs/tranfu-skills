#!/usr/bin/env python3
"""Unified, Self-Contained, DOM-Verified HTML Dashboard Renderer for agent-iter-craft.

Organically merges:
  - Multi-round Evolution Overview (V0 -> Vn curve + honest ledger separating relative `keep/discard` from absolute `PASS/FAIL`)
  - Cross-Version Side-by-Side Comparison Matrix (1 column per version, 1 row per dimension)
  - Interactive per-round Drill-Down (retention curve, persona heatmap, SSR cards, 1v1 Blind Arena, P0/P1/P2, artifact/samples links)

Works seamlessly in two modes:
  1. Experiment directory mode (`--dir <exp-dir>` containing `ledger.json` and `rounds/<r>/`):
     Shows Multi-Round Evolution Overview + Version Comparison Matrix + interactive Round Switcher.
  2. Single-round directory mode (`--dir <round-dir>` containing `review.json` or `panel_eval.json`):
     Shows the clean single-round drill-down without empty evolution chrome.

Built-in Node.js DOM verification guarantees 0 JS errors, 0 `undefined`/`NaN` leaks, and non-empty panels.
Zero external Python dependencies (Python 3 standard library only).
"""
import argparse
import html
import json
import math
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path


def esc(s: object) -> str:
    return html.escape(str(s if s is not None else ""))


def _gaussian_pmf(score: float) -> list[float]:
    vals = [math.exp(-((k - score) ** 2) / 0.45) for k in range(1, 6)]
    s = sum(vals) or 1.0
    return [round(v / s, 3) for v in vals]


STATE_NORM = {
    "accept": "accept", "hooked": "accept", "listen": "accept", "pass": "accept", "ok": "accept",
    "friction": "friction", "hesitate": "friction", "background": "friction", "warn": "friction",
    "reject": "reject", "drop": "reject", "skip": "reject", "fail": "reject",
}


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] Failed to parse {path}: {exc}", file=sys.stderr)
        return default


def normalize_candidate(cid: str, raw: dict, default_label: str = "", default_group: str = "exp") -> dict:
    personas_in = raw.get("personas") or []
    norm_personas = []
    max_segs = 0

    for idx, p in enumerate(personas_in, 1):
        segs_raw = p.get("segments") or p.get("chunks") or p.get("chunk_responses") or []
        norm_segs = []
        for s_idx, s in enumerate(segs_raw, 1):
            raw_st = str(s.get("state") or s.get("action") or "friction").lower().strip()
            norm_segs.append({
                "id": str(s.get("id") or s.get("chunk") or f"S{s_idx}"),
                "state": STATE_NORM.get(raw_st, "friction"),
                "reaction": str(s.get("reaction") or s.get("reason") or ""),
            })
        if not norm_segs:
            raw_fs = str(p.get("final_state") or "friction").lower().strip()
            norm_segs.append({
                "id": "整体",
                "state": STATE_NORM.get(raw_fs, "friction"),
                "reaction": str(p.get("summary_critique") or p.get("overall_reaction") or "无逐段记录"),
            })

        max_segs = max(max_segs, len(norm_segs))
        sc = p.get("ssr_score")
        if sc is None:
            sc = p.get("ssr_mean")
        sc = round(float(sc if sc is not None else 3.0), 2)

        raw_final = str(p.get("final_state") or norm_segs[-1]["state"]).lower().strip()
        pmf = p.get("ssr_pmf")
        if not isinstance(pmf, list) or len(pmf) != 5:
            pmf = _gaussian_pmf(sc)

        pid = str(p.get("id") or f"P{idx}")
        norm_personas.append({
            "id": pid,
            "name": str(p.get("name") or pid),
            "tag": str(p.get("tag") or ""),
            "ssr_score": sc,
            "ssr_pmf": pmf,
            "final_state": STATE_NORM.get(raw_final, "friction"),
            "segments": norm_segs,
            "summary_critique": str(
                p.get("summary_critique")
                or p.get("overall_reaction")
                or p.get("overall_comment")
                or norm_segs[-1]["reaction"]
                or ""
            ),
        })

    seg_labels = []
    if norm_personas and max_segs > 0:
        for si in range(max_segs):
            lbl = next((p["segments"][si]["id"] for p in norm_personas if si < len(p["segments"])), f"S{si + 1}")
            seg_labels.append(lbl)

    curve = raw.get("retention_curve")
    if not curve and norm_personas and max_segs > 0:
        curve = []
        for si in range(max_segs):
            kept = sum(
                1 for p in norm_personas
                if (p["segments"][si]["state"] if si < len(p["segments"]) else p["segments"][-1]["state"]) != "reject"
            )
            curve.append(round(100.0 * kept / len(norm_personas), 1))

    ssr_mean = raw.get("ssr_mean")
    if ssr_mean is None:
        ssr_mean = round(sum(p["ssr_score"] for p in norm_personas) / len(norm_personas), 2) if norm_personas else 0.0

    accept_pct = raw.get("accept_pct")
    if accept_pct is None:
        accept_pct = raw.get("retention_end_pct")
    if accept_pct is None:
        acc = sum(1 for p in norm_personas if p["final_state"] == "accept")
        accept_pct = round(100.0 * acc / len(norm_personas), 1) if norm_personas else 0.0

    return {
        "id": cid,
        "label": str(raw.get("label") or default_label or cid),
        "group": str(raw.get("group") or default_group),
        "verdict": str(raw.get("verdict") or ("PASS" if float(ssr_mean) >= 3.3 else "FAIL")).upper(),
        "framing_check": str(raw.get("framing_check") or "aligned"),
        "hard_constraint_failures": list(raw.get("hard_constraint_failures") or []),
        "hallucinations": list(raw.get("hallucinations") or []),
        "continuity_slips": list(raw.get("continuity_slips") or []),
        "ssr_mean": round(float(ssr_mean), 2),
        "accept_pct": round(float(accept_pct), 1),
        "retention_curve": curve or [],
        "segment_labels": seg_labels,
        "personas": norm_personas,
        "top_fixes": list(raw.get("top_fixes") or []),
    }


def _extract_candidates_from_review(rname: str, review_obj: dict, meta: dict) -> list[dict]:
    """Tolerate both flat review.json (top-level `personas`) and nested `candidates` wrappers."""
    out: list[dict] = []
    if review_obj.get("personas"):
        out.append(normalize_candidate(rname, review_obj, default_label=meta.get("label") or rname, default_group="exp"))
        return out

    nested = review_obj.get("candidates")
    if isinstance(nested, list) and nested:
        for idx, item in enumerate(nested, 1):
            if isinstance(item, dict):
                cid = str(item.get("id") or f"{rname}_c{idx}")
                out.append(normalize_candidate(cid, item, default_label=item.get("label") or cid, default_group=item.get("group") or "exp"))
    elif isinstance(nested, dict) and nested:
        for cid, item in nested.items():
            if isinstance(item, dict):
                out.append(normalize_candidate(str(cid), item, default_label=item.get("label") or str(cid), default_group=item.get("group") or "exp"))
    else:
        out.append(normalize_candidate(rname, review_obj, default_label=meta.get("label") or rname, default_group="exp"))
    return out


def _detect_local_link(base_dir: Path, round_dir: Path | None, explicit_rel: str, fallbacks: tuple[str, ...]) -> str:
    if explicit_rel:
        return explicit_rel
    if round_dir:
        for name in fallbacks:
            cand = round_dir / name
            if cand.exists():
                try:
                    return str(cand.relative_to(base_dir))
                except ValueError:
                    return cand.name
    return ""


def load_round_detail(round_dir: Path, fallback_name: str = "", base_dir: Path | None = None) -> dict:
    meta = load_json(round_dir / "meta.json", {}) or {}
    rname = str(meta.get("round") or fallback_name or round_dir.name)
    meta["round"] = rname

    candidates: list[dict] = []
    panel_eval = load_json(round_dir / "panel_eval.json", None)
    review_single = load_json(round_dir / "review.json", None)

    if isinstance(panel_eval, dict) and panel_eval:
        for cid, raw in panel_eval.items():
            if isinstance(raw, dict):
                candidates.append(normalize_candidate(cid, raw))
    elif isinstance(review_single, dict) and review_single:
        candidates.extend(_extract_candidates_from_review(rname, review_single, meta))
    else:
        for f in sorted(round_dir.glob("*review*.json")):
            raw = load_json(f, None)
            if isinstance(raw, dict) and (raw.get("personas") or raw.get("candidates")):
                candidates.extend(_extract_candidates_from_review(f.stem, raw, meta))

    order = {"exp": 0, "real": 1, "benchmark": 1, "ours": 2, "baseline": 2}
    candidates.sort(key=lambda c: (order.get(c["group"], 5), c["id"]))

    arena_raw = load_json(round_dir / "blind_arena.json", [])
    arena: list[dict] = []
    if isinstance(arena_raw, list) and arena_raw:
        for idx, m in enumerate(arena_raw, 1):
            if not isinstance(m, dict):
                continue
            arena.append({
                "match_id": str(m.get("match_id") or m.get("pair_id") or f"Match {idx}"),
                "label_left": str(m.get("label_left") or m.get("a_id") or "候选 A"),
                "label_right": str(m.get("label_right") or m.get("b_id") or "候选 B"),
                "winner_label": str(m.get("winner_label") or m.get("winner_id") or m.get("winner") or "平局"),
                "winner_group": str(m.get("winner_group") or "exp"),
                "verdict_summary": str(m.get("verdict_summary") or m.get("rationale") or ""),
                "dimensions": m.get("dimensions") if isinstance(m.get("dimensions"), dict) else {},
                "turing_note": str(m.get("turing_reason") or m.get("turing_note") or ""),
            })
    elif isinstance(review_single, dict) and isinstance(review_single.get("ab_comparison"), dict):
        ab = review_single["ab_comparison"]
        votes = ab.get("votes") or {}
        arena.append({
            "match_id": "A/B 盲测",
            "label_left": str(ab.get("label_a") or "样本 A"),
            "label_right": str(ab.get("label_b") or "样本 B"),
            "winner_label": f"{ab.get('winner', 'tie')} (A:{votes.get('A', 0)} / B:{votes.get('B', 0)} / 平:{votes.get('tie', 0)})",
            "winner_group": "exp",
            "verdict_summary": str(ab.get("rationale") or ""),
            "dimensions": {},
            "turing_note": "",
        })

    takeaways = load_json(round_dir / "takeaways.json", None)
    if not isinstance(takeaways, dict):
        p0, p1, p2 = [], [], []
        for c in candidates:
            for hf in c["hard_constraint_failures"]:
                p0.append(f"[硬约束失败] {hf}")
            for hl in c["hallucinations"]:
                p0.append(f"[事实编造] {hl}")
            for cs in c["continuity_slips"]:
                p0.append(f"[客观矛盾] {cs}")
            for tf in c["top_fixes"]:
                if isinstance(tf, dict):
                    loc = tf.get("location") or tf.get("source") or ""
                    issue = tf.get("issue") or ""
                    sug = tf.get("suggestion") or ""
                    p1.append(f"[{loc}] {issue}" + (f" → {sug}" if sug else ""))
                elif tf:
                    p1.append(str(tf))
        if meta.get("learning_case"):
            p2.append(f"外部学习案例：{meta['learning_case']}")
        if meta.get("extracted_technique"):
            p2.append(f"提炼原子技法：{meta['extracted_technique']}")
        if meta.get("single_change"):
            p2.append(f"本轮单变量改动：{meta['single_change']}")
        takeaways = {
            "P0": p0 or ["本轮无硬约束 / 事实编造 / 客观矛盾触发。"],
            "P1": p1 or ["暂无待修核心体验硬伤。"],
            "P2": p2 or ["暂无额外探索笔记。"],
            "titles": ["P0 · 硬伤与熔断红线", "P1 · 评审聚焦改点（Top Fixes）", "P2 · 本轮假设与标杆技法"],
        }
    else:
        takeaways.setdefault("P0", [])
        takeaways.setdefault("P1", [])
        takeaways.setdefault("P2", [])
        takeaways.setdefault("titles", takeaways.get("_custom_titles") or ["P0 · 必改硬伤", "P1 · 核心优化项", "P2 · 探索与标杆笔记"])

    root = base_dir or round_dir
    artifact_rel = _detect_local_link(root, round_dir, str(meta.get("artifact_relpath") or ""), ("artifact.html", "artifact.md", "report.md", "output.md"))
    samples_rel = _detect_local_link(root, round_dir, str(meta.get("samples_relpath") or ""), ("samples.html",))

    return {
        "round": rname,
        "meta": meta,
        "candidates": candidates,
        "arena": arena,
        "takeaways": takeaways,
        "artifact_relpath": artifact_rel,
        "samples_relpath": samples_rel,
    }


def _pick(obj: dict, *keys, default=None):
    """Return the first non-None (and non-empty string) value among alias keys."""
    if not isinstance(obj, dict):
        return default
    for k in keys:
        v = obj.get(k)
        if v is not None and v != "":
            return v
    return default


def find_round_dir(base_dir: Path, rname: str, rel_hint: str = "") -> Path | None:
    if rel_hint:
        p = (base_dir / rel_hint)
        if p.is_file():
            p = p.parent
        if p.is_dir():
            return p
    for cand in (
        base_dir / "rounds" / rname,
        base_dir / "rounds" / rname.lower(),
        base_dir / rname,
        base_dir / rname.lower(),
    ):
        if cand.is_dir():
            return cand
    # Case-insensitive fallback scan inside rounds/
    rounds_root = base_dir / "rounds"
    if rounds_root.is_dir():
        target_low = rname.lower().strip()
        for sub in sorted(rounds_root.iterdir()):
            if sub.is_dir() and sub.name.lower().strip() == target_low:
                return sub
    return None


def load_symposiums(target_dir: Path) -> list[dict]:
    """Discover and normalize optional Research Mode symposium JSON files (alias-tolerant)."""
    files: list[Path] = []
    symp_dir = target_dir / "symposiums"
    if symp_dir.is_dir():
        files.extend(sorted(symp_dir.glob("*.json")))
    root_symp = target_dir / "symposium.json"
    if root_symp.is_file():
        files.append(root_symp)
    rounds_root = target_dir / "rounds"
    if rounds_root.is_dir():
        for sub in sorted(rounds_root.iterdir()):
            if sub.is_dir():
                files.extend(sorted(sub.glob("symposium*.json")))
    out: list[dict] = []
    seen_ids: set[str] = set()
    for idx, f in enumerate(files, 1):
        raw = load_json(f, None)
        if not isinstance(raw, dict):
            continue
        sid = str(_pick(raw, "id", "symposium_id", "name", default=f"S{idx}"))
        if sid in seen_ids:
            continue
        seen_ids.add(sid)
        cm = _pick(raw, "confusion_summary", "confusion_matrix", "cm", default={}) or {}
        dossier = _pick(raw, "dossier", "forensic_dossier", "evidence", default={}) or {}

        raw_stages = _pick(raw, "dialogue_rounds", "stages", "rounds", "dialogue", default=[]) or []
        norm_stages = []
        for s_idx, st in enumerate(raw_stages, 1):
            if not isinstance(st, dict):
                continue
            raw_cards = _pick(st, "cards", "messages", "speeches", "experts", "entries", default=[]) or []
            norm_cards = []
            for c_idx, c in enumerate(raw_cards, 1):
                if not isinstance(c, dict):
                    continue
                norm_cards.append({
                    "expert_id": str(_pick(c, "expert_id", "id", default=f"E{c_idx}")),
                    "expert_name": str(_pick(c, "expert_name", "name", "speaker", "role", default=f"专家 {c_idx}")),
                    "distance": str(_pick(c, "distance", "domain_distance", "tag", default="专家")),
                    "target_anomaly": str(_pick(c, "target_anomaly", "target", "focus", default="")),
                    "gene": str(_pick(c, "gene", "formula", default="")),
                    "summary": str(_pick(c, "summary", "text", "content", "quote", "opinion", "message", default="")),
                    "prediction": str(_pick(c, "prediction", "action", "next_step", default="")),
                })
            norm_stages.append({
                "stage": str(_pick(st, "stage", "name", "title", "round", default=f"R{s_idx}")),
                "rule": str(_pick(st, "rule", "desc", "description", default="")),
                "cards": norm_cards,
            })

        raw_genes = _pick(raw, "gene_hypotheses", "genes", "hypotheses", "compiled_genes", default=[]) or []
        norm_genes = []
        for g_idx, g in enumerate(raw_genes, 1):
            if not isinstance(g, dict):
                continue
            norm_genes.append({
                "gene_id": str(_pick(g, "gene_id", "id", default=f"G{g_idx}")),
                "name": str(_pick(g, "name", "title", default=f"基因 {g_idx}")),
                "plain_rule": str(_pick(g, "plain_rule", "rule", "description", "summary", "formula", default="")),
                "formula": str(_pick(g, "formula", "expression", "code", default="")),
                "origin": str(_pick(g, "origin", "source", default="")),
                "target_error": str(_pick(g, "target_error", "target", default="")),
                "tested_in_round": str(_pick(g, "tested_in_round", "round", "verified_round", default="")),
                "oos_result": str(_pick(g, "oos_result", "result", "outcome", default="")),
                "status": str(_pick(g, "status", "verdict", default="pending")).lower(),
            })

        tp = int(cm.get("tp") or 0)
        fp = int(cm.get("fp") or 0)
        tn = int(cm.get("tn") or 0)
        fn = int(cm.get("fn") or 0)
        prec = float(cm.get("precision") or 0.0)
        rec = float(cm.get("recall") or 0.0)
        f1 = float(cm.get("f1") or 0.0)
        if (tp + fp) > 0 and prec == 0.0:
            prec = round(100.0 * tp / (tp + fp), 1)
        if (tp + fn) > 0 and rec == 0.0:
            rec = round(100.0 * tp / (tp + fn), 1)
        if (prec + rec) > 0 and f1 == 0.0:
            f1 = round(2.0 * prec * rec / (prec + rec), 1)

        dossier_issues: list[str] = []

        def _norm_tp_fp(items: list) -> list[dict]:
            res = []
            for i, it in enumerate(items, 1):
                if isinstance(it, dict):
                    tp_s = str(_pick(it, "tp_sample", "tp", "positive", default=""))
                    fp_s = str(_pick(it, "fp_sample", "fp", "negative", default=""))
                    q = str(_pick(it, "anomaly_question", "question", "anomaly", default=""))
                    if not tp_s or not fp_s:
                        dossier_issues.append(f"tp_vs_fp_pairs[{i-1}] 缺少 tp_sample 或 fp_sample")
                    res.append({
                        "pair_id": str(_pick(it, "pair_id", "id", "title", default=f"Pair-{i}")),
                        "shared_conditions": str(_pick(it, "shared_conditions", "shared", default="")),
                        "tp_sample": tp_s,
                        "fp_sample": fp_s,
                        "anomaly_question": q,
                    })
                else:
                    dossier_issues.append(f"tp_vs_fp_pairs[{i-1}] 是纯字符串而非结构化对象 {{pair_id, tp_sample, fp_sample, anomaly_question}}")
            return res

        def _norm_tp_fn(items: list) -> list[dict]:
            res = []
            for i, it in enumerate(items, 1):
                if isinstance(it, dict):
                    fn_s = str(_pick(it, "fn_sample", "fn", "missed", default=""))
                    q = str(_pick(it, "anomaly_question", "question", "anomaly", default=""))
                    if not fn_s:
                        dossier_issues.append(f"tp_vs_fn_pairs[{i-1}] 缺少 fn_sample")
                    res.append({
                        "pair_id": str(_pick(it, "pair_id", "id", "title", default=f"Miss-{i}")),
                        "tp_sample": str(_pick(it, "tp_sample", "tp", default="")),
                        "fn_sample": fn_s,
                        "anomaly_question": q,
                    })
                else:
                    dossier_issues.append(f"tp_vs_fn_pairs[{i-1}] 是纯字符串而非结构化对象 {{pair_id, fn_sample, anomaly_question}}")
            return res

        def _norm_eq(items: list) -> list[dict]:
            res = []
            for i, it in enumerate(items, 1):
                if isinstance(it, dict):
                    pa = str(_pick(it, "path_a", "a", default=""))
                    pc = str(_pick(it, "path_c", "c", default=""))
                    q = str(_pick(it, "question", "anomaly_question", default=""))
                    if not pa or not pc:
                        dossier_issues.append(f"equifinality_cases[{i-1}] 缺少 path_a 或 path_c")
                    res.append({
                        "case_id": str(_pick(it, "case_id", "id", "title", default=f"Eq-{i}")),
                        "shared_outcome_b": str(_pick(it, "shared_outcome_b", "outcome", default="")),
                        "path_a": pa,
                        "path_c": pc,
                        "question": q,
                    })
                else:
                    dossier_issues.append(f"equifinality_cases[{i-1}] 是纯字符串而非结构化对象 {{case_id, path_a, path_c, question}}")
            return res

        norm_tp_fp = _norm_tp_fp(list(_pick(dossier, "tp_vs_fp_pairs", "tp_fp_pairs", default=[]) or []))
        norm_tp_fn = _norm_tp_fn(list(_pick(dossier, "tp_vs_fn_pairs", "tp_fn_pairs", default=[]) or []))
        norm_eq = _norm_eq(list(_pick(dossier, "equifinality_cases", "ac_cases", "equifinality", default=[]) or []))

        raw_experts = list(raw.get("experts") or [])
        norm_experts = []
        for e_idx, e in enumerate(raw_experts, 1):
            if isinstance(e, dict):
                norm_experts.append({
                    "id": str(_pick(e, "id", "expert_id", default=f"E{e_idx}")),
                    "name": str(_pick(e, "name", "expert_name", default=f"专家 {e_idx}")),
                    "distance": str(_pick(e, "distance", "domain", "domain_distance", "tag", default="专家")),
                })
        if not norm_experts:
            seen_exp: set[str] = set()
            for st in norm_stages:
                for c in (st.get("cards") or []):
                    en = (c.get("expert_name") or "").strip()
                    if en and en not in seen_exp:
                        seen_exp.add(en)
                        norm_experts.append({
                            "id": c.get("expert_id") or f"E{len(norm_experts)+1}",
                            "name": en,
                            "distance": c.get("distance") or "专家",
                        })

        out.append({
            "id": sid,
            "source_file": f.name,
            "title": str(_pick(raw, "title", "name", default=f"跨界专家研讨会 {sid}")),
            "triggered_after_round": str(_pick(raw, "triggered_after_round", "after_round", "trigger_round", "round", default="")),
            "trigger_reason": str(_pick(raw, "trigger_reason", "reason", default="平台期触发跨界专家研讨会")),
            "topology_note": str(_pick(raw, "topology_note", "topology", default="星型中转 · 专家说人话，主 Agent 编基因")),
            "confusion_summary": {
                "tp": tp, "fp": fp, "tn": tn, "fn": fn,
                "precision": prec, "recall": rec, "f1": f1,
                "dataset_note": str(_pick(cm, "dataset_note", "note", default="仅探索集（未见 OOS 严格隔离）")),
            },
            "dossier": {
                "tp_vs_fp_pairs": norm_tp_fp,
                "tp_vs_fn_pairs": norm_tp_fn,
                "equifinality_cases": norm_eq,
                "exhausted_dimensions": list(_pick(dossier, "exhausted_dimensions", "blind_spots", default=[]) or []),
            },
            "_dossier_issues": dossier_issues,
            "experts": norm_experts,
            "dialogue_rounds": norm_stages,
            "gene_hypotheses": norm_genes,
        })
    return out


def load_workspace(target_dir: Path) -> dict:
    """Load either an experiment dir (ledger.json + rounds) or a single round dir."""
    ledger = load_json(target_dir / "ledger.json", None)
    symposiums = load_symposiums(target_dir)
    rounds_summary = []
    round_details = {}
    matched_round_dirs: set[Path] = set()
    root_samples = "samples.html" if (target_dir / "samples.html").exists() else ""

    if isinstance(ledger, dict) and isinstance(ledger.get("rounds"), list):
        for idx, r in enumerate(ledger["rounds"]):
            rname = str(_pick(r, "round", "version", "round_id", "id", "name", default=f"V{idx}"))
            m = _pick(r, "metrics", "eval", "scores", default={}) or {}
            ssr_core = _pick(m, "ssr_core", "ssr_mean", "ssr")
            if ssr_core is None:
                ssr_core = _pick(r, "ssr_core", "ssr_mean", "ssr")
            ssr_all = _pick(m, "ssr_all")
            if ssr_all is None:
                ssr_all = _pick(r, "ssr_all")
            if ssr_all is None:
                ssr_all = ssr_core
            acc = _pick(m, "accept_pct", "retention_end_pct", "accept_rate")
            if acc is None:
                acc = _pick(r, "accept_pct", "retention_end_pct", "accept_rate")

            rel_hint = str(_pick(r, "dashboard_relpath", "round_dir", "review_dir", "review_relpath", "path", default=""))
            rdir = find_round_dir(target_dir, rname, rel_hint)
            if rdir:
                matched_round_dirs.add(rdir.resolve())
            detail = load_round_detail(rdir, fallback_name=rname, base_dir=target_dir) if rdir else None

            gate_verdict = str(_pick(r, "gate_verdict", "absolute_verdict", default="")).upper()
            hard_defects = _pick(m, "hard_defect_count", "hard_defects")
            if hard_defects is None:
                hard_defects = _pick(r, "hard_defect_count", "hard_defects")
            persona_scores = {}

            if detail and detail["candidates"]:
                round_details[rname] = detail
                c0 = detail["candidates"][0]
                if ssr_core is None:
                    ssr_core = c0["ssr_mean"]
                if ssr_all is None:
                    ssr_all = c0["ssr_mean"]
                if acc is None:
                    acc = c0["accept_pct"]
                if not gate_verdict:
                    gate_verdict = str(c0.get("verdict") or "").upper()
                if hard_defects is None:
                    hard_defects = (
                        len(c0.get("hard_constraint_failures") or [])
                        + len(c0.get("hallucinations") or [])
                        + len(c0.get("continuity_slips") or [])
                    )
                for p in c0.get("personas") or []:
                    persona_scores[p["name"]] = p["ssr_score"]

            if not gate_verdict:
                gate_verdict = "PASS" if (m.get("hard_gate_pass") is not False and float(ssr_core or 0.0) >= 3.3 and int(hard_defects or 0) == 0) else "FAIL"

            art_rel = str(r.get("artifact_relpath") or (detail["artifact_relpath"] if detail else "") or "")
            smp_rel = str(r.get("samples_relpath") or (detail["samples_relpath"] if detail else "") or root_samples)

            rounds_summary.append({
                "round": rname,
                "base_checkpoint": str(r.get("base_checkpoint") or "-"),
                "hypothesis": str(r.get("hypothesis") or ""),
                "learning_case": str(r.get("learning_case") or r.get("prior_art_studied") or ""),
                "extracted_technique": str(r.get("extracted_technique") or ""),
                "single_change": str(r.get("single_change") or ""),
                "expansion_added": str(r.get("expansion_added") or ""),
                "metric_evolution": str(r.get("metric_evolution") or ""),
                "is_deep_reflection": bool(r.get("is_deep_reflection") or False),
                "symposium_gene": str(r.get("symposium_gene") or ""),
                "objective_note": str(m.get("objective_note") or ""),
                "verdict": str(r.get("verdict") or "keep").lower(),
                "gate_verdict": gate_verdict,
                "hard_defect_count": int(hard_defects or 0),
                "rolled_back_to": str(r.get("rolled_back_to") or ""),
                "reflection": str(r.get("reflection") or ""),
                "ssr_core": round(float(ssr_core or 0.0), 2),
                "ssr_all": round(float(ssr_all or 0.0), 2),
                "accept_pct": round(float(acc or 0.0), 1),
                "persona_count": m.get("persona_count") or len(persona_scores) or None,
                "sample_count": m.get("sample_count"),
                "blind_vs_best": str(m.get("blind_vs_best") or ""),
                "blind_vs_benchmark": str(m.get("blind_vs_benchmark") or m.get("blind_vs_human_benchmark") or ""),
                "artifact_relpath": art_rel,
                "samples_relpath": smp_rel,
                "persona_scores": persona_scores,
                "has_detail": rname in round_details,
            })

        raw_best = str(ledger.get("best_checkpoint") or (rounds_summary[-1]["round"] if rounds_summary else "V0"))
        # Case-insensitive normalization against actual rounds[].round
        by_low = {r["round"].lower(): r["round"] for r in rounds_summary}
        norm_best = by_low.get(raw_best.lower(), raw_best)

        return {
            "has_evolution": len(rounds_summary) > 0,
            "project": str(ledger.get("project") or target_dir.name),
            "primary_target": str(ledger.get("primary_target") or "核心产物质量"),
            "out_of_scope": str(ledger.get("out_of_scope") or "无特殊排除项"),
            "iteration_mode": str(ledger.get("iteration_mode") or "prompt"),
            "max_rounds": int(ledger.get("max_rounds") or 50),
            "stop_criteria": str(ledger.get("stop_criteria") or ""),
            "best_checkpoint": norm_best,
            "root_samples": root_samples,
            "rounds": rounds_summary,
            "details": round_details,
            "symposiums": symposiums,
            "_matched_round_dirs": [str(p) for p in matched_round_dirs],
        }

    # Single-round directory mode
    detail = load_round_detail(target_dir, base_dir=target_dir)
    rname = detail["round"]
    meta = detail["meta"]
    round_details[rname] = detail
    return {
        "has_evolution": False,
        "project": str(meta.get("title") or f"Iter Craft · {rname}"),
        "primary_target": str(meta.get("primary_target") or "核心产物质量（未显式指定）"),
        "out_of_scope": str(meta.get("out_of_scope") or "无特殊排除项"),
        "iteration_mode": str(meta.get("iteration_mode") or "prompt"),
        "max_rounds": int(meta.get("max_rounds") or 50),
        "stop_criteria": str(meta.get("stop_criteria") or ""),
        "best_checkpoint": rname,
        "root_samples": root_samples,
        "rounds": [],
        "details": round_details,
        "symposiums": symposiums,
    }


def validate_workspace_integrity(ws: dict, target_dir: Path, allow_incomplete: bool = False) -> None:
    """Fail-fast gate against silent schema drift (e.g. V11 all-zeros or empty symposiums)."""
    errors: list[str] = []
    warnings: list[str] = []

    rounds = ws.get("rounds") or []
    round_names = {r["round"] for r in rounds}
    if rounds and ws.get("best_checkpoint") and ws["best_checkpoint"] not in round_names:
        errors.append(
            f"ledger.json 的 best_checkpoint='{ws['best_checkpoint']}' 在 rounds {sorted(round_names)} 中不存在，请修正。"
        )
    matched_dirs = {Path(p).resolve() for p in (ws.get("_matched_round_dirs") or [])}

    rounds_root = target_dir / "rounds"
    unmatched_dirs: list[str] = []
    if rounds_root.is_dir():
        for sub in sorted(rounds_root.iterdir()):
            if sub.is_dir() and sub.resolve() not in matched_dirs:
                unmatched_dirs.append(sub.name)
    if unmatched_dirs:
        warnings.append(f"rounds/ 下存在未被 ledger.json 匹配的目录: {', '.join(unmatched_dirs)}")

    for r in rounds:
        if float(r.get("ssr_core") or 0.0) == 0.0 and float(r.get("accept_pct") or 0.0) == 0.0 and not r.get("has_detail"):
            hint = f"（检测到未匹配目录: {', '.join(unmatched_dirs)}）" if unmatched_dirs else ""
            errors.append(
                f"轮次 '{r['round']}' 核心指标全为 0（ssr_core=0.0, accept_pct=0.0）且未匹配到 review.json{hint}。"
                f"请检查 ledger.json 字段名（round/dashboard_relpath/metrics.ssr_core）或目录名是否一致。"
            )

    for sp in (ws.get("symposiums") or []):
        sid = sp.get("id") or "S?"
        src = sp.get("source_file") or "symposium.json"
        trig = sp.get("triggered_after_round") or ""
        if rounds and trig and trig not in round_names:
            errors.append(
                f"研讨会 {sid} ({src}) 的 triggered_after_round='{trig}' 在 ledger.json 轮次 {sorted(round_names)} 中不存在，曲线标记线将无法对齐。"
            )
        stages = sp.get("dialogue_rounds") or []
        non_empty_quotes = sum(1 for st in stages for c in (st.get("cards") or []) if (c.get("summary") or "").strip())
        if non_empty_quotes == 0:
            errors.append(f"研讨会 {sid} ({src}) 未解析到任何有效专家发言（请检查 dialogue_rounds[].cards[].summary）。")
        genes = sp.get("gene_hypotheses") or []
        valid_genes = sum(1 for g in genes if (g.get("name") or "").strip() and ((g.get("plain_rule") or g.get("formula") or "").strip()))
        if valid_genes == 0:
            errors.append(f"研讨会 {sid} ({src}) 未解析到任何有效基因条目（请检查 gene_hypotheses[].name / plain_rule）。")
        cm = sp.get("confusion_summary") or {}
        if (int(cm.get("tp") or 0) + int(cm.get("fp") or 0) + int(cm.get("tn") or 0) + int(cm.get("fn") or 0)) == 0:
            errors.append(f"研讨会 {sid} ({src}) 的 confusion_summary 全为 0（缺少真实 TP/FP/TN/FN 计数）。")
        for di in (sp.get("_dossier_issues") or []):
            errors.append(f"研讨会 {sid} ({src}) 案卷格式错误：{di}")
        dos = sp.get("dossier") or {}
        if not (dos.get("tp_vs_fp_pairs") or dos.get("tp_vs_fn_pairs") or dos.get("equifinality_cases")):
            errors.append(f"研讨会 {sid} ({src}) 的 dossier 案卷为空（至少需要 1 组结构化求异/找漏/求同对比）。")
        if int(cm.get("fn") or 0) == 0 and (dos.get("tp_vs_fn_pairs") or []):
            warnings.append(f"研讨会 {sid} ({src}) 口径提醒：confusion_summary.fn=0 但 dossier.tp_vs_fn_pairs 非空，请检查是否正负例视角反转（放行视角 vs 捉虫视角）。")
        if int(cm.get("fp") or 0) == 0 and (dos.get("tp_vs_fp_pairs") or []):
            warnings.append(f"研讨会 {sid} ({src}) 口径提醒：confusion_summary.fp=0 但 dossier.tp_vs_fp_pairs 非空，请检查是否正负例视角反转。")

    for w in warnings:
        print(f"[WARN] {w}", file=sys.stderr)
    if errors:
        msg = "Dashboard integrity check FAILED (防止静默渲染出全 0 / 空壳):\n  - " + "\n  - ".join(errors)
        if allow_incomplete:
            print(f"[WARN] {msg}", file=sys.stderr)
        else:
            raise RuntimeError(msg)


def verify_rendered_html(html_text: str, required_ids: list[str], expect_personas: bool, has_symposiums: bool = False) -> None:
    if not shutil.which("node"):
        print("[WARN] node not found in PATH; skipping DOM self-check.", file=sys.stderr)
        return
    start = html_text.find("<script>")
    end = html_text.rfind("</script>")
    if start == -1 or end == -1:
        raise RuntimeError("No <script> block found in dashboard HTML")
    js_code = html_text[start + len("<script>"):end]
    req_json = json.dumps(required_ids)
    exp_p = "true" if expect_personas else "false"

    harness = f"""
const elements = {{}};
function makeEl(id) {{
  return {{
    id, _innerHTML: '', value: '', dataset: {{}}, style: {{}},
    classList: {{ add(){{}}, remove(){{}}, toggle(){{}} }},
    set innerHTML(v) {{ this._innerHTML = String(v); }},
    get innerHTML() {{ return this._innerHTML; }},
    querySelectorAll() {{ return []; }},
    addEventListener() {{}},
  }};
}}
global.document = {{
  getElementById(id) {{
    if (!elements[id]) elements[id] = makeEl(id);
    return elements[id];
  }},
  querySelectorAll() {{ return []; }},
}};
{js_code}
const required = {req_json};
const empty = required.filter(id => !(elements[id] && elements[id].innerHTML && elements[id].innerHTML.trim().length > 5));
if (empty.length) {{
  console.error('EMPTY_SECTIONS:', empty.join(','));
  process.exit(2);
}}
const badLeaks = [];
for (const [id, el] of Object.entries(elements)) {{
  const text = (el.innerHTML || '').replace(/<[^>]+>/g, ' ');
  if (/\\bundefined\\b|\\bNaN\\b/.test(text)) {{
    badLeaks.push(id);
  }}
}}
if (badLeaks.length) {{
  console.error('UNDEFINED_OR_NAN_LEAK:', badLeaks.join(','));
  process.exit(3);
}}
if ({exp_p}) {{
  for (const pid of ['hm-container', 'ssr-cards']) {{
    const h = (elements[pid] && elements[pid].innerHTML) || '';
    if (h.includes('暂无热力图数据') || h.includes('暂无角色卡片')) {{
      console.error('PLACEHOLDER_PERSONA_RENDER:', pid);
      process.exit(4);
    }}
  }}
}}
if ({'true' if has_symposiums else 'false'}) {{
  for (const sv of ['dialogue', 'dossier', 'genes']) {{
    ACTIVE_SYMP_VIEW = sv;
    renderSymposiums();
    const sh = (elements['symp-content'] && elements['symp-content'].innerHTML) || '';
    const stxt = sh.replace(/<[^>]+>/g, ' ');
    if (sh.trim().length < 80 || /\\bundefined\\b|\\bNaN\\b/.test(stxt)) {{
      console.error('SYMPOSIUM_VIEW_BROKEN:', sv);
      process.exit(5);
    }}
  }}
}}
console.log('DOM_VERIFY_OK:', required.map(id => id + '=' + elements[id].innerHTML.length).join(' '));
"""
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as tf:
        tf.write(harness)
        tmp_path = Path(tf.name)
    try:
        res = subprocess.run(["node", str(tmp_path)], capture_output=True, text=True, timeout=15)
        if res.returncode != 0:
            raise RuntimeError(f"Dashboard JS verification FAILED:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
        print(res.stdout.strip())
    finally:
        tmp_path.unlink(missing_ok=True)


def build_html(ws: dict, title_override: str = "") -> tuple[str, list[str], bool]:
    project = title_override or ws["project"]
    mode_label = {
        "recipe": "迭代可复用配方（默认）",
        "prompt": "迭代可复用配方（提示词）",
        "artifact": "直接增量迭代一次性成品",
        "hybrid": "配方 + 成品混合",
        "research": "研究探索模式（解剖案卷 + 跨界研讨会 + 原子基因验证）",
    }.get(ws["iteration_mode"], ws["iteration_mode"])

    detail_keys = list(ws["details"].keys())
    initial_round = ws["best_checkpoint"] if ws["best_checkpoint"] in ws["details"] else (detail_keys[-1] if detail_keys else "")

    kpi_ssr, kpi_acc, kpi_hf, kpi_personas, kpi_gate = 0.0, 0.0, 0, 0, "REVIEW"
    if initial_round and ws["details"][initial_round]["candidates"]:
        c0 = ws["details"][initial_round]["candidates"][0]
        kpi_ssr = c0["ssr_mean"]
        kpi_acc = c0["accept_pct"]
        kpi_personas = len(c0["personas"])
        kpi_hf = len(c0["hard_constraint_failures"]) + len(c0["hallucinations"]) + len(c0["continuity_slips"])
        kpi_gate = c0["verdict"]
    elif ws["rounds"]:
        r_last = ws["rounds"][-1]
        kpi_ssr = r_last["ssr_core"]
        kpi_acc = r_last["accept_pct"]
        kpi_personas = int(r_last.get("persona_count") or 0)
        kpi_hf = int(r_last.get("hard_defect_count") or 0)
        kpi_gate = r_last.get("gate_verdict") or "REVIEW"

    expect_personas = bool(
        initial_round
        and ws["details"].get(initial_round, {}).get("candidates")
        and any(c.get("personas") for c in ws["details"][initial_round]["candidates"])
    )

    ssr_cls = "green" if kpi_ssr >= 3.8 else ("yellow" if kpi_ssr >= 3.2 else "red")
    acc_cls = "green" if kpi_acc >= 75 else ("yellow" if kpi_acc >= 50 else "red")
    hf_cls = "green" if kpi_hf == 0 else "red"
    gate_cls = "green" if (kpi_gate == "PASS" and kpi_hf == 0) else "red"

    ws["initial_round"] = initial_round
    payload_json = json.dumps(ws, ensure_ascii=False).replace("</", "<\\/")

    required_ids = []
    evo_html = ""
    if ws["has_evolution"]:
        required_ids.extend(["evo-svg", "ledger-tbl"])
        compare_html = ""
        if len(ws["rounds"]) >= 2:
            required_ids.append("compare-tbl")
            compare_html = """
  <div class="section">
    <div class="section-head">
      <div>
        <h2>⚖️ 跨版本横向对比（一列一版本 · 一行一维度）</h2>
        <div class="section-desc">默认并排对比首轮、当前最佳检查点与最新轮；点击下方标签可自由勾选/取消任意轮次</div>
      </div>
    </div>
    <div class="tabs" id="compare-tabs"></div>
    <div style="overflow-x:auto"><table id="compare-tbl"></table></div>
  </div>"""

        evo_html = f"""
  <div class="section" style="border-color:rgba(192,132,252,0.35)">
    <div class="section-head">
      <div>
        <h2>📈 多轮演进总览（V0 → Vn 曲线与诚实账本）</h2>
        <div class="section-desc">分离展示「相对裁决 keep/discard」与「绝对准入 PASS/FAIL」；点击带详细数据的行可联动下方盲审面板</div>
      </div>
    </div>
    <div class="chart-box" style="margin-bottom:16px">
      <svg id="evo-svg" viewBox="0 0 960 260" style="width:100%;max-height:270px;display:block"></svg>
    </div>
    <div style="overflow-x:auto"><table id="ledger-tbl"></table></div>
  </div>
  {compare_html}"""

    symposium_html = ""
    if ws.get("symposiums"):
        required_ids.append("symp-content")
        symposium_html = """
  <div class="section" id="symposium-section" style="border-color:rgba(251,191,36,0.4)">
    <div class="section-head">
      <div>
        <h2>🔬 研究解剖与边缘跨界专家研讨会（Symposium &amp; Gene Atlas）</h2>
        <div class="section-desc">平台期触发 · 混淆矩阵最小对比对（TP/FP/TN/FN）+ A/C 等价路径解剖 → 星型低冗余 3 轮跨界对话 → 原子基因回主闭环验真</div>
      </div>
      <div class="tabs" id="symp-id-tabs" style="margin-bottom:0"></div>
    </div>
    <div id="symp-meta-bar" class="symp-meta-bar"></div>
    <div class="tabs" id="symp-view-tabs"></div>
    <div id="symp-content"></div>
  </div>"""

    detail_html = ""
    if detail_keys:
        required_ids.extend(["summary-table", "ret-svg", "hm-container", "ssr-cards", "tier-grid"])
        if any(ws["details"][k]["arena"] for k in detail_keys):
            required_ids.append("arena-grid")
        round_switcher = """
  <div class="round-bar">
    <span style="font-size:13px;color:var(--muted);font-weight:600">🔍 查看单轮盲审详情：</span>
    <div class="tabs" id="round-tabs" style="margin-bottom:0"></div>
    <div id="round-links" style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap"></div>
  </div>""" if len(detail_keys) > 1 or ws["has_evolution"] else '<div id="round-links" style="margin-bottom:14px;display:flex;gap:8px;flex-wrap:wrap"></div>'

        detail_html = f"""
  {round_switcher}
  <div class="section">
    <div class="section-head">
      <div>
        <h2 id="detail-heading">1. 候选总览</h2>
        <div class="section-desc" id="detail-sub">汇总本轮参与盲审的候选版本（实验版 / 对照标杆 / 旧基线）核心指标与硬检状态</div>
      </div>
    </div>
    <div style="overflow-x:auto"><table id="summary-table"></table></div>
  </div>

  <div class="section">
    <div class="section-head">
      <div>
        <h2>2. 逐段 / 逐路径留存曲线与角色体验热力图</h2>
        <div class="section-desc">长内容按分段抽样，网页/原型按主路径顺序枚举，精准定位遇阻（friction）与弃用（reject）节点</div>
      </div>
    </div>
    <div class="chart-box">
      <svg id="ret-svg" viewBox="0 0 920 230" style="width:100%;max-height:240px;display:block"></svg>
      <div class="legend" id="ret-legend"></div>
    </div>
    <div style="margin-top:16px">
      <div class="tabs" id="hm-tabs"></div>
      <div id="hm-container"></div>
    </div>
  </div>

  <div class="section">
    <div class="section-head">
      <div>
        <h2>3. 独立角色 SSR 面板：大白话吐槽 → L1–L5 语义分布</h2>
        <div class="section-desc">1 角色 = 1 无状态独立 Subagent，先自由反馈再映射 L1–L5 分布，杜绝互相串味</div>
      </div>
    </div>
    <div class="tabs" id="ssr-tabs"></div>
    <div id="ssr-cards" class="persona-cards"></div>
  </div>

  <div class="section" id="arena-section">
    <div class="section-head">
      <div>
        <h2>4. 匿名 1v1 对照竞技场（Blind Arena）</h2>
        <div class="section-desc">候选版 vs 上一最佳版 / 外部真实标杆 · 去标识化盲测，防止内部自评分数膨胀</div>
      </div>
    </div>
    <div id="arena-grid" class="arena-grid"></div>
  </div>

  <div class="section">
    <div class="section-head">
      <div>
        <h2>5. 归因与下轮动作（P0 / P1 / P2）</h2>
        <div class="section-desc">从本轮盲审证据直接提炼下一轮唯一主改动靶子，绝不提前写死后续计划</div>
      </div>
    </div>
    <div id="tier-grid" class="tier-grid"></div>
  </div>"""

    stop_row = f'<div><span>🛑 停止条件：</span><strong>{esc(ws["stop_criteria"])}</strong></div>' if ws.get("stop_criteria") else ""
    root_smp_pill = f'<a class="link-pill" href="{esc(ws["root_samples"])}" target="_blank">🧪 打开样本明细</a>' if ws.get("root_samples") else ""

    html_out = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc(project)} · Iter Craft 看板</title>
<style>
  :root {{
    --bg:#0b0f17; --panel:#121826; --panel-2:#182032; --border:#253047;
    --text:#e6edf7; --muted:#94a3b8; --accent:#60a5fa;
    --green:#34d399; --yellow:#fbbf24; --red:#f87171; --purple:#c084fc;
  }}
  * {{ box-sizing:border-box; }}
  body {{
    margin:0; padding:0; background:var(--bg); color:var(--text);
    font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Noto Sans SC","Segoe UI",sans-serif;
    line-height:1.55;
  }}
  .wrap {{ max-width:1340px; margin:0 auto; padding:28px 24px 80px; }}
  header {{
    display:flex; flex-wrap:wrap; justify-content:space-between; align-items:flex-end;
    gap:16px; border-bottom:1px solid var(--border); padding-bottom:18px; margin-bottom:20px;
  }}
  .badge {{
    display:inline-block; font-size:12px; font-weight:700; letter-spacing:0.04em;
    padding:3px 10px; border-radius:999px; background:rgba(192,132,252,0.16); color:var(--purple);
    border:1px solid rgba(192,132,252,0.35); margin-bottom:8px;
  }}
  h1 {{ margin:0; font-size:25px; font-weight:700; }}
  .subtitle {{ color:var(--muted); font-size:13.5px; margin-top:5px; }}
  .scope-bar {{
    background:var(--panel); border:1px solid var(--border); border-radius:10px;
    padding:12px 16px; margin-bottom:20px; display:flex; flex-wrap:wrap; gap:18px; font-size:13px; align-items:center;
  }}
  .scope-bar span {{ color:var(--muted); }}
  .link-pill {{
    display:inline-block; padding:4px 10px; border-radius:8px; font-size:12px; font-weight:600;
    color:var(--accent); background:rgba(96,165,250,0.12); border:1px solid rgba(96,165,250,0.35);
    text-decoration:none;
  }}
  .link-pill:hover {{ background:rgba(96,165,250,0.22); }}
  .kpi-grid {{
    display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr));
    gap:14px; margin-bottom:22px;
  }}
  .kpi {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:16px 18px; }}
  .kpi-label {{ font-size:12px; color:var(--muted); }}
  .kpi-val {{ font-size:28px; font-weight:700; margin:6px 0 4px; }}
  .kpi-sub {{ font-size:12.5px; color:var(--muted); }}
  .green {{ color:var(--green); }} .red {{ color:var(--red); }}
  .yellow {{ color:var(--yellow); }} .blue {{ color:var(--accent); }} .purple {{ color:var(--purple); }}

  .round-bar {{
    display:flex; flex-wrap:wrap; align-items:center; gap:12px;
    background:var(--panel); border:1px solid rgba(96,165,250,0.35); border-radius:12px;
    padding:12px 16px; margin-bottom:20px; position:sticky; top:10px; z-index:20;
    backdrop-filter:blur(8px);
  }}
  .section {{
    background:var(--panel); border:1px solid var(--border); border-radius:14px;
    padding:20px 22px; margin-bottom:20px;
  }}
  .section-head {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:14px; }}
  .section h2 {{ margin:0; font-size:18px; font-weight:650; }}
  .section-desc {{ color:var(--muted); font-size:13px; margin:2px 0 0; }}

  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ padding:10px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }}
  th {{ color:var(--muted); font-weight:600; font-size:12px; background:rgba(255,255,255,0.02); white-space:nowrap; }}
  tr.clickable {{ cursor:pointer; }}
  tr.clickable:hover td {{ background:rgba(96,165,250,0.06); }}
  tr.active-row td {{ background:rgba(96,165,250,0.11); }}

  .tag {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:700; white-space:nowrap; }}
  .tag-exp {{ background:rgba(96,165,250,0.15); color:var(--accent); border:1px solid rgba(96,165,250,0.35); }}
  .tag-real, .tag-benchmark, .tag-keep {{ background:rgba(52,211,153,0.15); color:var(--green); border:1px solid rgba(52,211,153,0.35); }}
  .tag-ours, .tag-baseline, .tag-discard {{ background:rgba(248,113,113,0.15); color:var(--red); border:1px solid rgba(248,113,113,0.35); }}
  .tag-adjust, .tag-ablate, .tag-warn {{ background:rgba(251,191,36,0.15); color:var(--yellow); border:1px solid rgba(251,191,36,0.38); }}
  .tag-best {{ background:rgba(192,132,252,0.18); color:var(--purple); border:1px solid rgba(192,132,252,0.4); margin-left:4px; }}
  .tag-reflect {{ background:rgba(96,165,250,0.16); color:var(--accent); border:1px solid rgba(96,165,250,0.4); margin-top:4px; }}

  .tabs {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:14px; }}
  .tab {{
    background:var(--panel-2); color:var(--muted); border:1px solid var(--border);
    padding:6px 13px; border-radius:8px; cursor:pointer; font-size:13px; font-weight:600;
  }}
  .tab:hover {{ color:var(--text); border-color:#3b4b6b; }}
  .tab.active {{ background:rgba(96,165,250,0.18); color:var(--accent); border-color:var(--accent); }}

  .chart-box {{ background:var(--panel-2); border:1px solid var(--border); border-radius:10px; padding:16px; overflow-x:auto; }}
  .legend {{ display:flex; flex-wrap:wrap; gap:16px; margin-top:10px; font-size:12.5px; color:var(--muted); }}
  .legend-item {{ display:flex; align-items:center; gap:6px; }}
  .dot {{ width:10px; height:10px; border-radius:50%; display:inline-block; }}

  .heatmap-grid {{ display:grid; gap:8px; margin-top:12px; overflow-x:auto; }}
  .hm-row {{ display:grid; gap:8px; align-items:stretch; }}
  .hm-header {{ font-size:12px; color:var(--muted); font-weight:600; text-align:center; padding:4px; }}
  .hm-persona {{ background:var(--panel-2); border:1px solid var(--border); border-radius:8px; padding:8px 10px; font-size:12.5px; }}
  .hm-persona .sub {{ font-size:11px; color:var(--muted); }}
  .hm-cell {{ border-radius:8px; padding:8px 10px; font-size:12px; border:1px solid transparent; }}
  .hm-accept {{ background:rgba(52,211,153,0.13); border-color:rgba(52,211,153,0.35); color:#d1fae5; }}
  .hm-friction {{ background:rgba(251,191,36,0.12); border-color:rgba(251,191,36,0.35); color:#fef3c7; }}
  .hm-reject {{ background:rgba(248,113,113,0.15); border-color:rgba(248,113,113,0.4); color:#fee2e2; }}
  .hm-act {{ font-weight:700; font-size:11px; margin-bottom:3px; }}

  .persona-cards {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:12px; margin-top:14px; }}
  .p-card {{ background:var(--panel-2); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
  .p-head {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; gap:8px; }}
  .p-name {{ font-weight:650; font-size:14px; }}
  .p-score {{ font-weight:700; font-size:14px; padding:2px 9px; border-radius:6px; background:rgba(255,255,255,0.06); white-space:nowrap; }}
  .p-quote {{ font-size:13px; color:#dbe5f4; margin:6px 0 10px; }}
  .ssr-bars {{ display:flex; gap:4px; align-items:flex-end; height:26px; margin-top:6px; }}
  .ssr-col {{ flex:1; display:flex; flex-direction:column; align-items:center; gap:2px; }}
  .ssr-bar {{ width:100%; border-radius:3px 3px 0 0; min-height:2px; }}
  .ssr-lbl {{ font-size:10px; color:var(--muted); }}

  .arena-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(420px, 1fr)); gap:14px; }}
  .arena-card {{ background:var(--panel-2); border:1px solid var(--border); border-radius:12px; padding:16px 18px; }}
  .arena-vs {{ display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:10px; }}
  .arena-winner {{ font-size:12.5px; font-weight:700; padding:3px 10px; border-radius:999px; }}
  .arena-dims {{ display:grid; grid-template-columns:repeat(2, 1fr); gap:6px; margin:10px 0; font-size:12px; }}
  .arena-dim {{ background:rgba(255,255,255,0.03); padding:6px 8px; border-radius:6px; border:1px solid rgba(255,255,255,0.05); }}
  .turing-box {{ margin-top:10px; padding:10px 12px; border-radius:8px; font-size:12.5px; background:rgba(192,132,252,0.08); border:1px solid rgba(192,132,252,0.28); }}

  .tier-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(300px, 1fr)); gap:14px; }}
  .tier-card {{ background:var(--panel-2); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
  .tier-card h3 {{ margin:0 0 8px; font-size:14px; }}
  .tier-card ul {{ margin:0; padding-left:18px; font-size:13px; color:#dbe5f4; }}
  .tier-card li {{ margin-bottom:6px; }}

  .symp-meta-bar {{
    display:flex; flex-wrap:wrap; gap:10px 22px; align-items:center;
    padding:4px 0 14px; margin-bottom:14px; border-bottom:1px solid var(--border); font-size:12.5px; color:var(--muted);
  }}
  .symp-meta-bar strong {{ color:var(--text); font-weight:600; }}
  .cm-strip {{ display:flex; height:10px; border-radius:999px; overflow:hidden; background:var(--panel-2); margin:10px 0 14px; gap:2px; }}
  .cm-metrics {{ display:flex; flex-wrap:wrap; gap:20px; align-items:baseline; margin-bottom:18px; }}
  .cm-stat {{ display:flex; align-items:baseline; gap:6px; font-size:12.5px; color:var(--muted); }}
  .cm-stat b {{ font-size:20px; font-weight:700; }}
  .dos-list {{ display:flex; flex-direction:column; gap:0; margin-bottom:16px; }}
  .dos-row {{ display:grid; grid-template-columns:1fr 1.2fr; gap:18px; padding:11px 0; border-bottom:1px solid rgba(37,48,71,0.65); font-size:13px; align-items:start; }}
  .dos-row:last-child {{ border-bottom:none; }}
  .dos-q {{ color:#fde68a; font-weight:500; }}
  .tl-wrap {{ display:flex; flex-direction:column; gap:22px; padding-left:16px; border-left:2px solid var(--border); margin-top:6px; }}
  .tl-stage-head {{ display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; margin-bottom:10px; position:relative; }}
  .tl-dot {{ position:absolute; left:-22px; top:5px; width:10px; height:10px; border-radius:50%; background:var(--yellow); box-shadow:0 0 0 3px var(--panel); }}
  .tl-quotes {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:14px 20px; }}
  .tl-quote {{ padding:2px 0 2px 12px; border-left:3px solid var(--accent); }}
  .tl-quote.far {{ border-left-color:var(--purple); }}
  .tl-speaker {{ font-size:12.5px; font-weight:650; margin-bottom:4px; display:flex; align-items:center; gap:8px; }}
  .tl-speaker span {{ font-weight:400; font-size:11.5px; color:var(--muted); }}
  .tl-text {{ font-size:13.5px; color:#e2e8f0; line-height:1.6; }}
  .tl-sub {{ font-size:12px; color:var(--muted); margin-top:4px; }}
  .code-inline {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; color:#d8b4fe; background:rgba(192,132,252,0.09); padding:2px 6px; border-radius:4px; }}
  .genome-svg-wrap {{ margin:6px 0 18px; overflow-x:auto; }}
  .locus-list {{ display:flex; flex-direction:column; }}
  .locus-row {{ display:grid; grid-template-columns:110px 1fr 220px; gap:16px; align-items:center; padding:12px 0; border-bottom:1px solid rgba(37,48,71,0.65); }}
  .locus-row:last-child {{ border-bottom:none; }}
  .locus-row.knockout {{ opacity:0.68; }}
  .locus-id-wrap {{ display:flex; align-items:center; gap:10px; }}
  .dna-bars {{ display:flex; align-items:center; gap:2.5px; height:28px; }}
  .dna-bars i {{ display:block; width:3px; border-radius:2px; font-style:normal; }}
  .locus-code {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; color:#c4b5fd; margin-top:4px; }}
  .locus-row.knockout .locus-code {{ text-decoration:line-through; color:var(--muted); }}
  .locus-fit {{ text-align:right; }}
  .tag-symp {{ background:rgba(251,191,36,0.16); color:var(--yellow); border:1px solid rgba(251,191,36,0.4); margin-top:4px; }}
  .tag-far {{ background:rgba(192,132,252,0.16); color:var(--purple); border:1px solid rgba(192,132,252,0.38); }}
  .tag-near {{ background:rgba(96,165,250,0.15); color:var(--accent); border:1px solid rgba(96,165,250,0.35); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div class="badge">AGENT ITER CRAFT · UNIFIED DASHBOARD</div>
      <h1>{esc(project)}</h1>
      <div class="subtitle">明确停机目标 · 痛点驱动学标杆与深度反思 · 无偏分批扩样 · 独立并发盲审 · DOM 自检防空壳</div>
    </div>
    <div style="text-align:right;font-size:13px;color:var(--muted)">
      <div>当前最佳检查点：<strong style="color:var(--purple);font-size:16px">{esc(ws["best_checkpoint"])}</strong> <span class="{gate_cls}" style="font-weight:700">({esc(kpi_gate)})</span></div>
      <div>迭代模式：<strong style="color:var(--text)">{esc(mode_label)}</strong> · 上限 {ws["max_rounds"]} 轮</div>
    </div>
  </header>

  <div class="scope-bar">
    <div><span>🎯 核心评审物：</span><strong>{esc(ws["primary_target"])}</strong></div>
    <div><span>🚫 非重点/仅载体：</span><strong>{esc(ws["out_of_scope"])}</strong></div>
    {stop_row}
    {root_smp_pill}
  </div>

  <div class="kpi-grid">
    <div class="kpi">
      <div class="kpi-label">当前最佳 / 最新 SSR 均分</div>
      <div class="kpi-val {ssr_cls}">{kpi_ssr:.2f} <span style="font-size:15px;color:var(--muted)">/ 5.0</span></div>
      <div class="kpi-sub">L1 不可用 → L5 行业顶级标杆</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">最终认可 / 留存率</div>
      <div class="kpi-val {acc_cls}">{kpi_acc:.1f}%</div>
      <div class="kpi-sub">终态为 accept 的独立角色占比</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">熔断红线（硬伤 / 编造 / 矛盾）</div>
      <div class="kpi-val {hf_cls}">{kpi_hf} 项</div>
      <div class="kpi-sub">{"零触发 · 满足准入门禁" if kpi_hf == 0 else "存在未解决硬伤 · 严禁宣布达标停机"}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">实验规模</div>
      <div class="kpi-val blue">{len(ws["rounds"]) or 1} / {ws["max_rounds"]} 轮 · {kpi_personas} 角</div>
      <div class="kpi-sub">含详细盲审面板：{len(detail_keys)} 轮</div>
    </div>
  </div>
  {evo_html}
  {symposium_html}
  {detail_html}
</div>

<script>
const WS = {payload_json};
const PALETTE = ['#60a5fa', '#34d399', '#f87171', '#c084fc', '#fbbf24', '#38bdf8'];
let ACTIVE_ROUND = WS.initial_round || '';
let COMPARE_SELECTED = [];
function esc(s) {{ return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }}
function fmtNum(v, d = 2) {{ const n = Number(v); return Number.isFinite(n) ? n.toFixed(d) : '0.00'; }}

function renderVerdictBadge(r) {{
  const dec = String(r.verdict || 'keep').toLowerCase();
  const gate = String(r.gate_verdict || 'FAIL').toUpperCase();
  const hf = Number(r.hard_defect_count || 0);
  if (dec === 'keep') {{
    if (gate === 'PASS' && hf === 0) {{
      return `<span class="tag tag-keep">KEEP · PASS</span>`;
    }}
    const reason = hf > 0 ? `仍 ${{gate}} · ${{hf}}硬伤` : `仍 ${{gate}}`;
    return `<span class="tag tag-warn">KEEP (${{esc(reason)}})</span>`;
  }}
  const cls = dec === 'discard' ? 'tag-discard' : 'tag-adjust';
  return `<span class="tag ${{cls}}">${{esc(dec.toUpperCase())}} · ${{esc(gate)}}</span>`;
}}

// --- A. Multi-Round Evolution Overview ---
function renderEvolution() {{
  const rounds = WS.rounds || [];
  if (!WS.has_evolution || !rounds.length) return;

  const svg = document.getElementById('evo-svg');
  const W = 960, H = 260, pL = 56, pR = 56, pT = 26, pB = 38;
  const pw = W - pL - pR, ph = H - pT - pB;
  const n = rounds.length;
  const xs = rounds.map((_, i) => pL + (pw * i) / Math.max(1, n - 1));
  const ySSR = v => pT + ph * (1 - Math.max(0, Math.min(5, v)) / 5);
  const yRet = v => pT + ph * (1 - Math.max(0, Math.min(100, v)) / 100);
  let out = '';
  for (const s of [1, 2, 3, 4, 5]) {{
    const y = ySSR(s);
    out += `<line x1="${{pL}}" y1="${{y}}" x2="${{W - pR}}" y2="${{y}}" stroke="#253047" stroke-dasharray="4 4" />`;
    out += `<text x="${{pL - 10}}" y="${{y + 4}}" fill="#94a3b8" font-size="11" text-anchor="end">${{s}}.0</text>`;
    out += `<text x="${{W - pR + 10}}" y="${{y + 4}}" fill="#94a3b8" font-size="11" text-anchor="start">${{s * 20}}%</text>`;
  }}
  rounds.forEach((r, i) => {{
    const isBest = r.round === WS.best_checkpoint;
    out += `<text x="${{xs[i]}}" y="${{H - 12}}" fill="${{isBest ? '#c084fc' : '#e6edf7'}}" font-size="12" font-weight="${{isBest ? '700' : '500'}}" text-anchor="middle">${{esc(r.round)}}</text>`;
  }});
  const drawLine = (vals, yFn, color, dash = '') => {{
    const pts = vals.map((v, i) => `${{xs[i]}},${{yFn(v)}}`).join(' ');
    if (vals.length > 1) out += `<polyline fill="none" stroke="${{color}}" stroke-width="2.8" stroke-dasharray="${{dash}}" points="${{pts}}" />`;
    vals.forEach((v, i) => {{
      out += `<circle cx="${{xs[i]}}" cy="${{yFn(v)}}" r="4.5" fill="${{color}}"><title>${{esc(rounds[i].round)}}: ${{v}}</title></circle>`;
    }});
  }};
  drawLine(rounds.map(r => r.ssr_core), ySSR, '#60a5fa');
  drawLine(rounds.map(r => r.ssr_all), ySSR, '#c084fc', '5 3');
  drawLine(rounds.map(r => r.accept_pct), yRet, '#34d399', '2 3');
  (WS.symposiums || []).forEach(sp => {{
    const idx = rounds.findIndex(r => r.round === sp.triggered_after_round);
    if (idx >= 0) {{
      const mx = idx < rounds.length - 1 ? (xs[idx] + xs[idx + 1]) / 2 : xs[idx] + 12;
      out += `<line x1="${{mx}}" y1="${{pT}}" x2="${{mx}}" y2="${{H - pB}}" stroke="#fbbf24" stroke-width="2" stroke-dasharray="5 3" />`;
      out += `<rect x="${{mx - 48}}" y="${{pT - 2}}" width="96" height="18" rx="4" fill="#182032" stroke="#fbbf24" stroke-width="1" />`;
      out += `<text x="${{mx}}" y="${{pT + 10}}" fill="#fbbf24" font-size="10.5" font-weight="700" text-anchor="middle">🔬 研讨会 ${{esc(sp.id)}}</text>`;
    }}
  }});
  out += `<g font-size="11.5" fill="#94a3b8">
    <circle cx="${{pL + 8}}" cy="12" r="4" fill="#60a5fa"/><text x="${{pL + 16}}" y="16">核心盘 SSR</text>
    <circle cx="${{pL + 105}}" cy="12" r="4" fill="#c084fc"/><text x="${{pL + 113}}" y="16">全量扩容 SSR</text>
    <circle cx="${{pL + 218}}" cy="12" r="4" fill="#34d399"/><text x="${{pL + 226}}" y="16">认可/留存率 %</text>
  </g>`;
  svg.innerHTML = out;

  const tbl = document.getElementById('ledger-tbl');
  let h = '<thead><tr><th>轮次</th><th>单变量改动 &amp; 假设</th><th>学习案例 &amp; 标尺演进</th><th>稳定性扩容</th><th>核心指标</th><th>相对裁决 / 准入</th><th>诚实反思</th></tr></thead><tbody>';
  for (const r of rounds) {{
    const bestBadge = r.round === WS.best_checkpoint ? '<span class="tag tag-best">BEST</span>' : '';
    const refBadge = r.is_deep_reflection ? '<div><span class="tag tag-reflect">🧠 深度反思</span></div>' : '';
    const sympBadge = r.symposium_gene ? `<div><span class="tag tag-symp">🔬 ${{esc(r.symposium_gene)}}</span></div>` : '';
    const learnParts = [];
    if (r.learning_case) learnParts.push(`案例：${{r.learning_case}}`);
    if (r.extracted_technique) learnParts.push(`技法：${{r.extracted_technique}}`);
    if (r.metric_evolution) learnParts.push(`📏 标尺：${{r.metric_evolution}}`);
    const learn = learnParts.join(' / ') || '—';
    const expInfo = r.expansion_added || ((r.persona_count || r.sample_count) ? `${{r.persona_count || '-'}}角 · ${{r.sample_count || '-'}}样` : '核心基线');
    const metrics = [
      `核心SSR: <strong>${{fmtNum(r.ssr_core, 2)}}</strong>`,
      r.ssr_all !== r.ssr_core ? `全量SSR: <strong>${{fmtNum(r.ssr_all, 2)}}</strong>` : '',
      `认可: <strong>${{fmtNum(r.accept_pct, 1)}}%</strong>`,
      `硬伤: <strong class="${{r.hard_defect_count === 0 ? 'green' : 'red'}}">${{r.hard_defect_count}}</strong>`,
      r.objective_note ? `<span style="color:#fbbf24">${{esc(r.objective_note)}}</span>` : '',
      r.blind_vs_best ? `vs最佳: ${{esc(r.blind_vs_best)}}` : '',
      r.blind_vs_benchmark ? `vs标杆: ${{esc(r.blind_vs_benchmark)}}` : '',
    ].filter(Boolean).join('<br>');
    const rb = r.rolled_back_to ? `<div style="font-size:11px;color:var(--red);margin-top:3px">回滚→${{esc(r.rolled_back_to)}}</div>` : '';
    const links = [
      r.artifact_relpath ? `<a class="link-pill" style="padding:2px 6px;font-size:11px;margin-top:4px" href="${{esc(r.artifact_relpath)}}" target="_blank" onclick="event.stopPropagation()">产物</a>` : '',
      r.samples_relpath ? `<a class="link-pill" style="padding:2px 6px;font-size:11px;margin-top:4px" href="${{esc(r.samples_relpath)}}" target="_blank" onclick="event.stopPropagation()">样本</a>` : '',
    ].filter(Boolean).join(' ');
    const rowCls = [r.has_detail ? 'clickable' : '', r.round === ACTIVE_ROUND ? 'active-row' : ''].filter(Boolean).join(' ');
    h += `<tr class="${{rowCls}}" data-round="${{esc(r.round)}}">
      <td style="white-space:nowrap"><strong>${{esc(r.round)}}</strong>${{bestBadge}}<div style="font-size:11px;color:var(--muted)">base: ${{esc(r.base_checkpoint)}}</div>${{refBadge}}${{sympBadge}}${{links ? `<div style="margin-top:3px">${{links}}</div>` : ''}}</td>
      <td><strong>${{esc(r.single_change)}}</strong><div style="font-size:12px;color:var(--muted);margin-top:3px">${{esc(r.hypothesis)}}</div></td>
      <td style="font-size:12.5px">${{esc(learn)}}</td>
      <td style="font-size:12.5px">${{esc(expInfo)}}</td>
      <td style="font-size:12.5px;white-space:nowrap">${{metrics}}</td>
      <td>${{renderVerdictBadge(r)}}${{rb}}</td>
      <td style="font-size:12.5px;color:#dbe5f4">${{esc(r.reflection)}}</td>
    </tr>`;
  }}
  h += '</tbody>';
  tbl.innerHTML = h;
  tbl.querySelectorAll('tr.clickable').forEach(tr => {{
    tr.addEventListener('click', () => selectRound(tr.dataset.round));
  }});
}}

// --- A2. Cross-Version Side-by-Side Comparison Matrix ---
function initCompare() {{
  const rounds = WS.rounds || [];
  if (rounds.length < 2) return;
  const picks = [];
  const addUnique = rn => {{ if (rn && !picks.includes(rn) && rounds.some(r => r.round === rn)) picks.push(rn); }};
  addUnique(rounds[0].round);
  addUnique(WS.best_checkpoint);
  addUnique(rounds[rounds.length - 1].round);
  COMPARE_SELECTED = picks;
  renderCompare();
}}

function renderCompare() {{
  const rounds = WS.rounds || [];
  const tabBox = document.getElementById('compare-tabs');
  const tbl = document.getElementById('compare-tbl');
  if (!tabBox || !tbl || rounds.length < 2) return;

  tabBox.innerHTML = rounds.map(r => {{
    const active = COMPARE_SELECTED.includes(r.round);
    return `<button class="tab ${{active ? 'active' : ''}}" data-cmp="${{esc(r.round)}}">${{esc(r.round)}}${{r.round === WS.best_checkpoint ? ' ★' : ''}}</button>`;
  }}).join('');
  tabBox.querySelectorAll('.tab').forEach(btn => {{
    btn.addEventListener('click', () => {{
      const rn = btn.dataset.cmp;
      if (COMPARE_SELECTED.includes(rn)) {{
        if (COMPARE_SELECTED.length > 1) COMPARE_SELECTED = COMPARE_SELECTED.filter(x => x !== rn);
      }} else {{
        COMPARE_SELECTED.push(rn);
      }}
      renderCompare();
    }});
  }});

  const cols = COMPARE_SELECTED.map(rn => rounds.find(r => r.round === rn)).filter(Boolean);
  const allPersonas = [];
  cols.forEach(r => {{
    Object.keys(r.persona_scores || {{}}).forEach(pn => {{
      if (!allPersonas.includes(pn)) allPersonas.push(pn);
    }});
  }});

  const rows = [
    ['相对裁决 / 绝对准入', r => renderVerdictBadge(r)],
    ['核心盘 SSR', r => `<strong>${{fmtNum(r.ssr_core, 2)}}</strong> / 5.0`],
    ['全量扩容 SSR', r => `<strong>${{fmtNum(r.ssr_all, 2)}}</strong> / 5.0`],
    ['认可 / 留存率', r => `<strong>${{fmtNum(r.accept_pct, 1)}}%</strong>`],
    ['硬伤 / 编造 / 矛盾', r => `<strong class="${{r.hard_defect_count === 0 ? 'green' : 'red'}}">${{r.hard_defect_count}} 项</strong>`],
    ['角色数 · 样本数', r => `${{r.persona_count ?? '-'}} 角 · ${{r.sample_count ?? '-'}} 样`],
    ['单变量改动', r => esc(r.single_change || '—')],
    ['深度反思 / 标尺演进', r => [r.is_deep_reflection ? '🧠 深度反思' : '', r.metric_evolution ? `📏 ${{r.metric_evolution}}` : ''].filter(Boolean).map(esc).join('<br>') || '—'],
  ];
  allPersonas.forEach(pn => {{
    rows.push([`角色 · ${{pn}}`, r => {{
      const v = (r.persona_scores || {{}})[pn];
      return v === undefined ? '<span style="color:var(--muted)">—</span>' : `<strong>${{fmtNum(v, 2)}}</strong>`;
    }}]);
  }});

  let html = '<thead><tr><th style="width:190px">对比维度</th>' +
    cols.map(r => `<th>${{esc(r.round)}}${{r.round === WS.best_checkpoint ? ' <span class="tag tag-best">BEST</span>' : ''}}</th>`).join('') +
    '</tr></thead><tbody>';
  for (const [label, fn] of rows) {{
    html += `<tr><td style="color:var(--muted);font-weight:600;white-space:nowrap">${{esc(label)}}</td>` +
      cols.map(r => `<td>${{fn(r)}}</td>`).join('') + '</tr>';
  }}
  html += '</tbody>';
  tbl.innerHTML = html;
}}

// --- B. Single-Round Drill-Down ---
function renderRoundTabs() {{
  const box = document.getElementById('round-tabs');
  if (!box) return;
  const keys = Object.keys(WS.details || {{}});
  box.innerHTML = keys.map(k =>
    `<button class="tab ${{k === ACTIVE_ROUND ? 'active' : ''}}" data-round="${{esc(k)}}">${{esc(k)}}${{k === WS.best_checkpoint ? ' ★' : ''}}</button>`
  ).join('');
  box.querySelectorAll('.tab').forEach(btn => {{
    btn.addEventListener('click', () => selectRound(btn.dataset.round));
  }});
}}

function renderCandTabs(containerId, cands, onSelect) {{
  const el = document.getElementById(containerId);
  if (!el) return;
  if (cands.length <= 1) {{
    el.innerHTML = '';
    if (cands[0]) onSelect(cands[0]);
    return;
  }}
  el.innerHTML = cands.map((c, idx) =>
    `<button class="tab ${{idx === 0 ? 'active' : ''}}" data-idx="${{idx}}">${{esc(c.label)}}</button>`
  ).join('');
  el.querySelectorAll('.tab').forEach(btn => {{
    btn.addEventListener('click', () => {{
      el.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      onSelect(cands[Number(btn.dataset.idx)]);
    }});
  }});
  onSelect(cands[0]);
}}

function renderHeatmap(cand) {{
  const box = document.getElementById('hm-container');
  if (!cand || !cand.personas.length) {{ box.innerHTML = '<div style="color:var(--muted)">暂无热力图数据</div>'; return; }}
  const actMap = {{ accept: ['🟢 认可', 'hm-accept'], friction: ['🟡 遇阻', 'hm-friction'], reject: ['🔴 放弃', 'hm-reject'] }};
  const maxS = Math.max(1, ...cand.personas.map(p => (p.segments || []).length));
  const segLabels = cand.segment_labels?.length ? cand.segment_labels : Array.from({{length: maxS}}, (_, i) => `S${{i+1}}`);
  const gridStyle = `grid-template-columns: 185px repeat(${{maxS}}, minmax(140px, 1fr));`;
  let html = `<div class="heatmap-grid"><div class="hm-row" style="${{gridStyle}}"><div class="hm-header" style="text-align:left">独立评审角色</div>` +
    segLabels.slice(0, maxS).map(lbl => `<div class="hm-header">${{esc(lbl)}}</div>`).join('') + `</div>`;
  for (const p of cand.personas) {{
    html += `<div class="hm-row" style="${{gridStyle}}"><div class="hm-persona"><div><strong>${{esc(p.name)}}</strong></div><div class="sub">${{esc(p.tag || p.id)}}</div></div>`;
    for (let i = 0; i < maxS; i++) {{
      const seg = p.segments[i];
      if (!seg) {{ html += `<div class="hm-cell" style="background:rgba(255,255,255,0.02);color:var(--muted)">—</div>`; continue; }}
      const [lbl, cls] = actMap[seg.state] || ['🟡 遇阻', 'hm-friction'];
      html += `<div class="hm-cell ${{cls}}"><div class="hm-act">${{lbl}}</div><div>${{esc(seg.reaction)}}</div></div>`;
    }}
    html += `</div>`;
  }}
  html += `</div>`;
  box.innerHTML = html;
}}

function renderSSRCards(cand) {{
  const box = document.getElementById('ssr-cards');
  if (!cand || !cand.personas.length) {{ box.innerHTML = '<div style="color:var(--muted)">暂无角色卡片</div>'; return; }}
  box.innerHTML = cand.personas.map(p => {{
    const sc = Number(p.ssr_score ?? 0);
    const c = sc >= 3.8 ? 'green' : (sc >= 3.2 ? 'yellow' : 'red');
    const pmf = p.ssr_pmf || [0,0,0,0,0];
    const bars = pmf.map((prob, idx) =>
      `<div class="ssr-col"><div class="ssr-bar" style="height:${{Math.max(3, Math.round(prob * 26))}}px;background:${{idx >= 3 ? 'var(--green)' : (idx === 2 ? 'var(--yellow)' : 'var(--red)')}}"></div><div class="ssr-lbl">L${{idx+1}}</div></div>`
    ).join('');
    return `<div class="p-card">
      <div class="p-head">
        <div><div class="p-name">${{esc(p.name)}}</div><div style="font-size:11.5px;color:var(--muted)">${{esc(p.tag || p.id)}}</div></div>
        <div class="p-score ${{c}}">SSR ${{fmtNum(sc, 2)}}</div>
      </div>
      <div class="p-quote">“${{esc(p.summary_critique)}}”</div>
      <div style="font-size:11px;color:var(--muted)">语义锚点概率分布（L1 不可用 → L5 顶级标杆）</div>
      <div class="ssr-bars">${{bars}}</div>
    </div>`;
  }}).join('');
}}

function selectRound(rname) {{
  const d = (WS.details || {{}})[rname];
  if (!d) return;
  ACTIVE_ROUND = rname;
  renderRoundTabs();
  document.querySelectorAll('#ledger-tbl tr[data-round]').forEach(tr => {{
    tr.classList.toggle('active-row', tr.dataset.round === rname);
  }});

  const rLinks = document.getElementById('round-links');
  if (rLinks) {{
    const rMeta = (WS.rounds || []).find(r => r.round === rname) || {{}};
    const art = rMeta.artifact_relpath || d.artifact_relpath || '';
    const smp = rMeta.samples_relpath || d.samples_relpath || '';
    rLinks.innerHTML = [
      art ? `<a class="link-pill" href="${{esc(art)}}" target="_blank">📄 查看 ${{esc(rname)}} 产物</a>` : '',
      smp ? `<a class="link-pill" href="${{esc(smp)}}" target="_blank">🧪 查看样本明细</a>` : '',
    ].filter(Boolean).join('');
  }}

  const heading = document.getElementById('detail-heading');
  if (heading) heading.innerHTML = `1. ${{esc(rname)}} 候选总览`;

  const cands = d.candidates || [];
  const groupLabel = {{ exp: '实验版', real: '真实标杆', benchmark: '真实标杆', ours: '旧基线', baseline: '旧基线' }};
  let tblHtml = '<thead><tr><th>候选对象</th><th>SSR 均分</th><th>认可/留存率</th><th>方向校验</th><th>硬伤/编造/矛盾</th><th>角色数</th><th>绝对准入</th></tr></thead><tbody>';
  for (const c of cands) {{
    const scCls = c.ssr_mean >= 3.8 ? 'green' : (c.ssr_mean >= 3.2 ? 'yellow' : 'red');
    const hf = (c.hard_constraint_failures?.length || 0) + (c.hallucinations?.length || 0) + (c.continuity_slips?.length || 0);
    const vCls = (c.verdict === 'PASS' && hf === 0) ? 'green' : 'red';
    tblHtml += `<tr>
      <td><span class="tag tag-${{esc(c.group)}}">${{esc(groupLabel[c.group] || c.group)}}</span> <strong>${{esc(c.label)}}</strong></td>
      <td><strong class="${{scCls}}">${{fmtNum(c.ssr_mean, 2)}}</strong> / 5</td>
      <td>${{fmtNum(c.accept_pct, 1)}}%</td>
      <td>${{esc(c.framing_check)}}</td>
      <td class="${{hf === 0 ? 'green' : 'red'}}">${{hf}} 项</td>
      <td>${{(c.personas || []).length}}</td>
      <td><strong class="${{vCls}}">${{esc(c.verdict)}}</strong></td>
    </tr>`;
  }}
  tblHtml += '</tbody>';
  document.getElementById('summary-table').innerHTML = tblHtml;

  const svg = document.getElementById('ret-svg');
  const legend = document.getElementById('ret-legend');
  const W = 920, H = 230, padL = 56, padR = 24, padT = 18, padB = 34;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const maxN = Math.max(2, ...cands.map(c => (c.retention_curve || []).length));
  const xs = Array.from({{length: maxN}}, (_, i) => padL + (plotW * i) / Math.max(1, maxN - 1));
  const labels = (cands[0]?.segment_labels?.length ? cands[0].segment_labels : Array.from({{length: maxN}}, (_, i) => `S${{i+1}}`));
  let out = '';
  for (const pct of [0, 25, 50, 75, 100]) {{
    const y = padT + plotH * (1 - pct / 100);
    out += `<line x1="${{padL}}" y1="${{y}}" x2="${{W - padR}}" y2="${{y}}" stroke="#253047" stroke-dasharray="${{pct === 0 ? '' : '4 4'}}" />`;
    out += `<text x="${{padL - 10}}" y="${{y + 4}}" fill="#94a3b8" font-size="11" text-anchor="end">${{pct}}%</text>`;
  }}
  for (let i = 0; i < maxN; i++) out += `<text x="${{xs[i]}}" y="${{H - 10}}" fill="#94a3b8" font-size="11.5" text-anchor="middle">${{esc(labels[i] || ('S'+(i+1)))}}</text>`;
  let legHtml = '';
  cands.forEach((c, idx) => {{
    const curve = c.retention_curve || [];
    if (!curve.length) return;
    const col = c.group === 'real' || c.group === 'benchmark' ? '#34d399' : (c.group === 'ours' || c.group === 'baseline' ? '#f87171' : PALETTE[idx % PALETTE.length]);
    const pts = curve.map((v, i) => `${{xs[i]}},${{padT + plotH * (1 - v / 100)}}`).join(' ');
    if (curve.length > 1) out += `<polyline fill="none" stroke="${{col}}" stroke-width="2.6" points="${{pts}}" />`;
    curve.forEach((v, i) => {{
      out += `<circle cx="${{xs[i]}}" cy="${{padT + plotH * (1 - v / 100)}}" r="4.2" fill="${{col}}"><title>${{esc(c.label)}}: ${{v}}%</title></circle>`;
    }});
    legHtml += `<div class="legend-item"><span class="dot" style="background:${{col}}"></span><span>${{esc(c.label)}} (终态 ${{fmtNum(c.accept_pct, 1)}}%)</span></div>`;
  }});
  svg.innerHTML = out;
  legend.innerHTML = legHtml;

  renderCandTabs('hm-tabs', cands, renderHeatmap);
  renderCandTabs('ssr-tabs', cands, renderSSRCards);

  const arenaSec = document.getElementById('arena-section');
  const arenaGrid = document.getElementById('arena-grid');
  if (d.arena && d.arena.length) {{
    arenaSec.style.display = 'block';
    arenaGrid.innerHTML = d.arena.map(m => {{
      const winCls = m.winner_group === 'real' || m.winner_group === 'benchmark' ? 'tag-real' : (m.winner_group === 'ours' ? 'tag-ours' : 'tag-exp');
      const dims = Object.entries(m.dimensions || {{}}).map(([k, v]) =>
        `<div class="arena-dim"><span style="color:var(--muted)">${{esc(k)}}：</span><strong>${{esc(v)}}</strong></div>`
      ).join('');
      const turing = m.turing_note ? `<div class="turing-box"><strong>🕵️ AI 味辨识：</strong> ${{esc(m.turing_note)}}</div>` : '';
      return `<div class="arena-card">
        <div class="arena-vs">
          <div>
            <div style="font-size:12px;color:var(--muted)">${{esc(m.match_id)}}</div>
            <div style="font-size:15px;font-weight:650;margin-top:2px">${{esc(m.label_left)}} <span style="color:var(--muted)">vs</span> ${{esc(m.label_right)}}</div>
          </div>
          <span class="arena-winner ${{winCls}}">胜出：${{esc(m.winner_label)}}</span>
        </div>
        <div style="font-size:13px;color:#dbe5f4;margin-bottom:8px">${{esc(m.verdict_summary)}}</div>
        ${{dims ? `<div class="arena-dims">${{dims}}</div>` : ''}}
        ${{turing}}
      </div>`;
    }}).join('');
  }} else {{
    arenaSec.style.display = 'none';
    arenaGrid.innerHTML = '';
  }}

  const tk = d.takeaways || {{}};
  const titles = tk.titles || ['P0 · 必改硬伤', 'P1 · 核心优化项', 'P2 · 探索与标杆笔记'];
  const tiers = [[titles[0], 'red', tk.P0 || []], [titles[1], 'yellow', tk.P1 || []], [titles[2], 'blue', tk.P2 || []]];
  document.getElementById('tier-grid').innerHTML = tiers.map(([title, cls, list]) =>
    `<div class="tier-card"><h3 class="${{cls}}">${{esc(title)}}</h3><ul>` +
    (list.length ? list.map(x => `<li>${{esc(x)}}</li>`).join('') : '<li style="color:var(--muted)">无</li>') +
    `</ul></div>`
  ).join('');
}}

// --- A3. Research Symposium & Atomic Gene Atlas ---
let ACTIVE_SYMP_IDX = 0;
let ACTIVE_SYMP_VIEW = 'dialogue';

function renderSymposiums() {{
  const symps = WS.symposiums || [];
  if (!symps.length) return;
  const sp = symps[ACTIVE_SYMP_IDX] || symps[0];
  const idTabs = document.getElementById('symp-id-tabs');
  if (idTabs) {{
    idTabs.innerHTML = symps.map((s, i) =>
      `<button class="tab ${{i === ACTIVE_SYMP_IDX ? 'active' : ''}}" data-sidx="${{i}}">${{esc(s.id)}} · ${{esc(s.triggered_after_round || '平台期')}}后</button>`
    ).join('');
    idTabs.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => {{
      ACTIVE_SYMP_IDX = Number(b.dataset.sidx);
      renderSymposiums();
    }}));
  }}

  const metaBar = document.getElementById('symp-meta-bar');
  if (metaBar) {{
    const expertsTxt = (sp.experts || []).map(e => `${{esc(e.name)}}（${{esc(e.distance || '专家')}}）`).join(' · ');
    metaBar.innerHTML = `
      <div>触发：<strong>${{esc(sp.trigger_reason)}}</strong></div>
      <div>机制：<strong>${{esc(sp.topology_note)}}</strong></div>
      <div>席位：<strong>${{expertsTxt}}</strong></div>
    `;
  }}

  const views = [
    ['dialogue', '① 跨界 3 轮自然语言研讨'],
    ['dossier', '② 会前反常案卷（TP/FP/FN + A/C）'],
    ['genes', '③ 主 Agent 基因编译与 OOS 验真'],
  ];
  const vTabs = document.getElementById('symp-view-tabs');
  if (vTabs) {{
    vTabs.innerHTML = views.map(([k, lbl]) =>
      `<button class="tab ${{k === ACTIVE_SYMP_VIEW ? 'active' : ''}}" data-sview="${{k}}">${{lbl}}</button>`
    ).join('');
    vTabs.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => {{
      ACTIVE_SYMP_VIEW = b.dataset.sview;
      renderSymposiums();
    }}));
  }}

  const box = document.getElementById('symp-content');
  if (!box) return;

  if (ACTIVE_SYMP_VIEW === 'dossier') {{
    const cm = sp.confusion_summary || {{}};
    const dos = sp.dossier || {{}};
    const tot = Math.max(1, (cm.tp || 0) + (cm.fp || 0) + (cm.fn || 0) + (cm.tn || 0));
    let h = `<div style="font-size:12px;color:var(--muted)">${{esc(cm.dataset_note || '')}} · Precision <strong>${{fmtNum(cm.precision, 1)}}%</strong> · Recall <strong>${{fmtNum(cm.recall, 1)}}%</strong> · F1 <strong>${{fmtNum(cm.f1, 1)}}%</strong></div>`;
    h += `<div class="cm-strip">
      <div style="width:${{((cm.tp||0)/tot*100).toFixed(1)}}%;background:var(--green)" title="TP ${{cm.tp||0}}"></div>
      <div style="width:${{((cm.fp||0)/tot*100).toFixed(1)}}%;background:var(--red)" title="FP ${{cm.fp||0}}"></div>
      <div style="width:${{((cm.fn||0)/tot*100).toFixed(1)}}%;background:var(--yellow)" title="FN ${{cm.fn||0}}"></div>
      <div style="width:${{((cm.tn||0)/tot*100).toFixed(1)}}%;background:var(--accent);opacity:0.5" title="TN ${{cm.tn||0}}"></div>
    </div>
    <div class="cm-metrics">
      <div class="cm-stat"><b class="green">${{cm.tp ?? 0}}</b> <span>TP 正确命中</span></div>
      <div class="cm-stat"><b class="red">${{cm.fp ?? 0}}</b> <span>FP 条件满却未发生</span></div>
      <div class="cm-stat"><b class="yellow">${{cm.fn ?? 0}}</b> <span>FN 条件未满却发生</span></div>
      <div class="cm-stat"><b class="blue">${{cm.tn ?? 0}}</b> <span>TN 正确排除</span></div>
    </div>`;

    const rowsHtml = [];
    (dos.tp_vs_fp_pairs || []).forEach(p => {{
      rowsHtml.push(`<div class="dos-row">
        <div>
          <div style="font-weight:650;margin-bottom:4px;color:var(--red)">求异 · ${{esc(p.pair_id || '')}}</div>
          <div style="color:var(--muted);font-size:12px">正例：${{esc(p.tp_sample || '')}}</div>
          <div style="color:var(--muted);font-size:12px;margin-top:2px">反例：${{esc(p.fp_sample || '')}}</div>
        </div>
        <div class="dos-q">${{esc(p.anomaly_question || '')}}</div>
      </div>`);
    }});
    (dos.tp_vs_fn_pairs || []).forEach(p => {{
      rowsHtml.push(`<div class="dos-row">
        <div>
          <div style="font-weight:650;margin-bottom:4px;color:var(--yellow)">找漏 · ${{esc(p.pair_id || '')}}</div>
          <div style="color:var(--muted);font-size:12px">漏报：${{esc(p.fn_sample || '')}}</div>
        </div>
        <div class="dos-q">${{esc(p.anomaly_question || '')}}</div>
      </div>`);
    }});
    (dos.equifinality_cases || []).forEach(c => {{
      rowsHtml.push(`<div class="dos-row">
        <div>
          <div style="font-weight:650;margin-bottom:4px;color:var(--purple)">求同 · ${{esc(c.case_id || '')}}</div>
          <div style="color:var(--muted);font-size:12px">A：${{esc(c.path_a || '')}} · C：${{esc(c.path_c || '')}}</div>
        </div>
        <div class="dos-q">${{esc(c.question || '')}}</div>
      </div>`);
    }});
    if (rowsHtml.length) h += `<div class="dos-list">${{rowsHtml.join('')}}</div>`;

    if ((dos.exhausted_dimensions || []).length) {{
      h += `<div style="font-size:12px;color:var(--muted);padding-top:8px">已证伪盲区（禁止重复）：${{dos.exhausted_dimensions.map(esc).join(' · ')}}</div>`;
    }}
    box.innerHTML = h;
    return;
  }}

  if (ACTIVE_SYMP_VIEW === 'dialogue') {{
    const stages = sp.dialogue_rounds || [];
    box.innerHTML = `<div class="tl-wrap">` + stages.map(st => {{
      const quotes = (st.cards || []).map(c => {{
        const isFar = String(c.distance || '').includes('远');
        return `<div class="tl-quote ${{isFar ? 'far' : ''}}">
          <div class="tl-speaker">${{esc(c.expert_name || c.expert_id || '专家')}} <span>${{esc(c.distance || '')}}${{c.target_anomaly ? ' · ' + esc(c.target_anomaly) : ''}}</span></div>
          <div class="tl-text">“${{esc(c.summary || '')}}”</div>
          ${{c.prediction ? `<div class="tl-sub">▸ ${{esc(c.prediction)}}</div>` : ''}}
        </div>`;
      }}).join('');
      return `<div>
        <div class="tl-stage-head">
          <span class="tl-dot"></span>
          <strong style="font-size:14px;color:var(--yellow)">${{esc(st.stage || '')}}</strong>
          <span style="font-size:12px;color:var(--muted)">${{esc(st.rule || '')}}</span>
        </div>
        <div class="tl-quotes">${{quotes}}</div>
      </div>`;
    }}).join('') + `</div>`;
    return;
  }}

  // genes view (SVG Genome Chromosome Sequence + Locus Expression Rows)
  const genes = sp.gene_hypotheses || [];
  const activeGenes = genes.filter(g => String(g.status || '').toLowerCase() === 'verified');
  const koGenes = genes.filter(g => String(g.status || '').toLowerCase() !== 'verified');

  // Build sleek horizontal SVG Chromosome Sequence
  const W = 940, H = koGenes.length ? 168 : 96;
  const mainY = 44, koY = 124;
  let svg = `<svg viewBox="0 0 ${{W}} ${{H}}" style="width:100%;max-height:${{H + 10}}px;display:block">`;
  // Subtle double-helix sine backbone behind main strand
  let wave1 = '', wave2 = '';
  for (let x = 28; x <= W - 150; x += 12) {{
    const dy = Math.sin((x - 28) / 24) * 5;
    wave1 += `${{x}},${{(mainY + dy).toFixed(1)}} `;
    wave2 += `${{x}},${{(mainY - dy).toFixed(1)}} `;
  }}
  svg += `<polyline fill="none" stroke="rgba(192,132,252,0.22)" stroke-width="1.5" points="${{wave1}}" />`;
  svg += `<polyline fill="none" stroke="rgba(52,211,153,0.22)" stroke-width="1.5" points="${{wave2}}" />`;
  svg += `<line x1="28" y1="${{mainY}}" x2="${{W - 148}}" y2="${{mainY}}" stroke="#34d399" stroke-width="2.5" stroke-opacity="0.7" />`;

  // Start codon
  svg += `<circle cx="28" cy="${{mainY}}" r="5" fill="#60a5fa" />`;
  svg += `<text x="28" y="${{mainY - 14}}" fill="#94a3b8" font-size="10.5" text-anchor="middle">5' 起点</text>`;

  // Expressed active exons on main strand
  const nAct = Math.max(1, activeGenes.length);
  const segSpan = (W - 220) / nAct;
  activeGenes.forEach((g, idx) => {{
    const cx = 74 + segSpan * idx + segSpan * 0.45;
    const bw = Math.min(230, segSpan - 36);
    const bx = cx - bw / 2;
    const col = idx % 2 === 0 ? '#34d399' : '#c084fc';
    svg += `<rect x="${{bx}}" y="${{mainY - 16}}" width="${{bw}}" height="32" rx="16" fill="#121826" stroke="${{col}}" stroke-width="2" />`;
    svg += `<circle cx="${{bx + 16}}" cy="${{mainY}}" r="4" fill="${{col}}" />`;
    const shortName = String(g.name || '').slice(0, 13);
    svg += `<text x="${{bx + 28}}" y="${{mainY + 4}}" fill="#e6edf7" font-size="12" font-weight="700">${{esc(g.gene_id)}} · ${{esc(shortName)}}</text>`;
    svg += `<text x="${{cx}}" y="${{mainY - 23}}" fill="${{col}}" font-size="10.5" font-weight="600" text-anchor="middle">显性表达 · ${{esc(g.tested_in_round || '')}}</text>`;
  }});

  // Phenotype output node at 3' end
  svg += `<polygon points="${{W - 152}},${{mainY - 5}} ${{W - 142}},${{mainY}} ${{W - 152}},${{mainY + 5}}" fill="#34d399" />`;
  svg += `<rect x="${{W - 138}}" y="${{mainY - 18}}" width="126" height="36" rx="8" fill="rgba(52,211,153,0.14)" stroke="#34d399" stroke-width="1.5" />`;
  svg += `<text x="${{W - 75}}" y="${{mainY - 2}}" fill="#34d399" font-size="11" font-weight="700" text-anchor="middle">3' 表达表型</text>`;
  svg += `<text x="${{W - 75}}" y="${{mainY + 12}}" fill="#e6edf7" font-size="11" font-weight="600" text-anchor="middle">BEST · ${{esc(WS.best_checkpoint || 'PASS')}}</text>`;

  // Spliced-out / knocked-out genes branching below
  if (koGenes.length) {{
    const koSpan = (W - 220) / koGenes.length;
    koGenes.forEach((g, idx) => {{
      const cx = 74 + koSpan * idx + koSpan * 0.45;
      const bw = Math.min(220, koSpan - 36);
      const bx = cx - bw / 2;
      svg += `<path d="M ${{cx}} ${{mainY + 16}} C ${{cx}} ${{mainY + 52}}, ${{cx}} ${{koY - 40}}, ${{cx}} ${{koY - 15}}" fill="none" stroke="#f87171" stroke-width="1.4" stroke-dasharray="4 3" stroke-opacity="0.65" />`;
      svg += `<rect x="${{bx}}" y="${{koY - 15}}" width="${{bw}}" height="30" rx="15" fill="rgba(248,113,113,0.06)" stroke="rgba(248,113,113,0.45)" stroke-width="1.4" stroke-dasharray="4 3" />`;
      const shortName = String(g.name || '').slice(0, 12);
      svg += `<text x="${{cx}}" y="${{koY + 4}}" fill="#fca5a5" font-size="11.5" text-anchor="middle">✕ ${{esc(g.gene_id)}} · ${{esc(shortName)}}</text>`;
      svg += `<text x="${{cx}}" y="${{koY + 28}}" fill="#94a3b8" font-size="10" text-anchor="middle">OOS 淘汰剪接 · ${{esc(g.tested_in_round || '')}}</text>`;
    }});
  }}
  svg += `</svg>`;

  const barcodeHeights = [[12, 24, 16, 26], [22, 14, 26, 18], [18, 26, 12, 20], [26, 16, 22, 14]];
  const rows = genes.map((g, idx) => {{
    const isOk = String(g.status || '').toLowerCase() === 'verified';
    const col = isOk ? (idx % 2 === 0 ? 'var(--green)' : 'var(--purple)') : 'var(--red)';
    const hs = barcodeHeights[idx % barcodeHeights.length];
    const bars = hs.map(h => `<i style="height:${{h}}px;background:${{col}};opacity:${{isOk ? '0.9' : '0.45'}}"></i>`).join('');
    const desc = g.plain_rule || g.formula || '';
    const roundPrefix = g.tested_in_round ? `${{g.tested_in_round}} · ` : '';
    return `<div class="locus-row ${{isOk ? '' : 'knockout'}}">
      <div class="locus-id-wrap">
        <div class="dna-bars">${{bars}}</div>
        <div>
          <div style="font-weight:700;font-size:14px;color:${{isOk ? 'var(--text)' : 'var(--red)'}}">${{esc(g.gene_id || '')}}</div>
          <div style="font-size:11px;color:var(--muted)">${{isOk ? '显性保留' : '淘汰'}}</div>
        </div>
      </div>
      <div>
        <div style="font-size:13.5px;font-weight:650">${{esc(g.name || '')}}</div>
        <div style="font-size:12.5px;color:var(--muted);margin-top:2px;${{isOk ? '' : 'text-decoration:line-through'}}">${{esc(desc)}}</div>
      </div>
      <div class="locus-fit">
        <div style="font-size:13px;font-weight:650;color:${{isOk ? 'var(--green)' : 'var(--red)'}}">${{esc(roundPrefix + (g.oos_result || '—'))}}</div>
      </div>
    </div>`;
  }}).join('');

  box.innerHTML = `
    <div class="genome-svg-wrap">${{svg}}</div>
    <div class="locus-list">${{rows}}</div>
  `;
}}

renderEvolution();
initCompare();
renderSymposiums();
if (ACTIVE_ROUND) selectRound(ACTIVE_ROUND);
</script>
</body>
</html>
"""
    return html_out, required_ids, expect_personas


def main() -> int:
    ap = argparse.ArgumentParser(description="Render unified, DOM-verified HTML dashboard (agent-iter-craft)")
    ap.add_argument("target_dir", nargs="?", help="Experiment dir (with ledger.json) or single round dir (with review.json)")
    ap.add_argument("--dir", dest="dir_flag", help="Alias for target_dir")
    ap.add_argument("--out", help="Output HTML path (default: <target_dir>/dashboard.html)")
    ap.add_argument("--title", default="", help="Optional custom page title")
    ap.add_argument("--open", action="store_true", help="Open rendered HTML in default browser")
    ap.add_argument("--allow-incomplete", action="store_true", help="Warn instead of failing on zero-metric rounds or incomplete symposiums")
    args = ap.parse_args()

    target = args.dir_flag or args.target_dir
    if not target:
        ap.error("Please provide --dir <exp_or_round_dir> or positional directory")

    td = Path(target).expanduser().resolve()
    if not td.exists():
        print(f"ERROR: directory not found: {td}", file=sys.stderr)
        return 1

    ws = load_workspace(td)
    validate_workspace_integrity(ws, td, allow_incomplete=args.allow_incomplete)
    ws.pop("_matched_round_dirs", None)
    for sp in (ws.get("symposiums") or []):
        sp.pop("_dossier_issues", None)
    html_out, required_ids, expect_personas = build_html(ws, title_override=args.title)
    verify_rendered_html(html_out, required_ids, expect_personas, has_symposiums=bool(ws.get("symposiums")))

    out_path = Path(args.out).expanduser().resolve() if args.out else (td / "dashboard.html")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_out, encoding="utf-8")
    print(f"Dashboard written to: {out_path}")

    if args.open:
        webbrowser.open(out_path.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
