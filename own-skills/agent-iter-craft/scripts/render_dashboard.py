#!/usr/bin/env python3
"""Live Interactive HTML Dashboard Renderer for agent-iter-craft (V3).

Generates a single, self-contained HTML dashboard (`dashboard.html`) from an
experiment directory so the human can monitor progress in real time, audit
personas early, inspect per-round x per-segment evaluations, and spot framing
or AI-slop drift before wasting later rounds.

Zero external dependencies (Python 3 standard library only).
"""
import argparse
import datetime
import html
import json
import re
import sys
import webbrowser
from pathlib import Path


def clean_md_inline(text: str) -> str:
    """Strip raw Markdown/HTML inline syntax for clean human-readable display."""
    if not text:
        return ""
    s = str(text)
    s = re.sub(r"<br\s*/?>", " \n ", s, flags=re.I)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\s+\n\s+", "\n", s)
    return s.strip()


def split_persona_label(raw: str) -> tuple[str, str, bool]:
    """Parse raw persona heading/cell like '`P0_framing_critic`（本质立意拷问官）'
    into (machine_id, clean_human_name, is_holdout_hint).
    """
    s = clean_md_inline(raw)
    is_holdout = bool(re.search(r"holdout|未见角色", s, re.I))

    m = re.match(r"^([A-Za-z0-9_\u4e00-\u9fff-]+?)\s*[（(](.+)[）)]\s*$", s)
    if m:
        pid = m.group(1).strip()
        name = m.group(2).strip()
    else:
        pid = s.strip()
        name = ""

    if re.match(r"^H\d+", pid, re.I):
        is_holdout = True

    name = re.sub(r"^(?:Holdout\s*)?(?:未见角色|回归角色|新增角色)\s*[：:]\s*", "", name, flags=re.I).strip()

    if not name:
        name = fallback_human_name(pid)
    return pid, name, is_holdout


def fallback_human_name(pid: str) -> str:
    """Convert raw machine ID like 'P2_visual_director' into clean readable title if no Chinese name exists."""
    s = str(pid or "").strip()
    m = re.match(r"^[PH]\d+[_-](.+)$", s, re.I)
    if m:
        body = m.group(1).replace("_", " ").replace("-", " ").strip()
        if re.search(r"[\u4e00-\u9fff]", body):
            return body
        return " ".join(w.upper() if len(w) <= 2 else w.capitalize() for w in body.split())
    return s or "评审角色"


def parse_anchors(raw: str) -> dict:
    """Split Hero / Anti ref text cleanly without leaking ** or <br>."""
    cleaned = clean_md_inline(raw)
    hero, anti = "", ""
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    for ln in lines:
        m_h = re.match(r"^(?:Hero(?:\s*ref)?|正例(?:锚点)?)\s*[：:]\s*(.+)$", ln, re.I)
        m_a = re.match(r"^(?:Anti(?:\s*ref)?|反例(?:锚点)?)\s*[：:]\s*(.+)$", ln, re.I)
        if m_h:
            hero = m_h.group(1).strip()
        elif m_a:
            anti = m_a.group(1).strip()
    return {"hero": hero, "anti": anti, "raw": cleaned}


def parse_personas_md(md_text: str) -> list[dict]:
    """Parse personas.md (handles Markdown tables or ### headings)."""
    personas = []
    lines = [ln.strip() for ln in md_text.splitlines() if ln.strip()]
    table_rows = [ln for ln in lines if ln.startswith("|") and ln.endswith("|")]
    if len(table_rows) >= 3:
        headers = [c.strip().lower() for c in table_rows[0].strip("|").split("|")]
        for row in table_rows[2:]:
            if re.match(r"^\|[\s:\-|]+\|$", row):
                continue
            cols = [c.strip() for c in row.strip("|").split("|")]
            if len(cols) < 2:
                continue
            pid, name, is_holdout = split_persona_label(cols[0])
            item = {
                "id": pid,
                "name": name,
                "tier": "Holdout" if is_holdout else "Val",
                "context": "",
                "radar": "",
                "tone": "",
                "anchors": {"hero": "", "anti": "", "raw": ""},
            }
            for h, val in zip(headers, cols):
                if any(k in h for k in ("分层", "tier", "split", "layer")):
                    item["tier"] = clean_md_inline(val)
                elif any(k in h for k in ("场景", "触发", "context", "trigger")):
                    item["context"] = clean_md_inline(val)
                elif any(k in h for k in ("雷达", "关注", "radar", "focus")):
                    item["radar"] = clean_md_inline(val)
                elif any(k in h for k in ("风格", "口吻", "tone", "style")):
                    item["tone"] = clean_md_inline(val)
                elif any(k in h for k in ("锚点", "正", "反", "hero", "anti", "ref")):
                    item["anchors"] = parse_anchors(val)
            if not item["context"] and len(cols) >= 2:
                item["context"] = clean_md_inline(cols[1])
            if not item["radar"] and len(cols) >= 3:
                item["radar"] = clean_md_inline(cols[2])
            if not item["anchors"]["raw"] and len(cols) >= 4:
                item["anchors"] = parse_anchors(cols[-1])
            personas.append(item)
        if personas:
            return personas

    blocks = re.split(r"(?m)^#{2,3}\s+", md_text)
    for b in blocks[1:]:
        blines = b.splitlines()
        title = blines[0].strip()
        if not re.search(r"(P\d|H\d|角色|Persona)", title, re.I):
            continue
        pid, name, is_holdout = split_persona_label(title)
        body = "\n".join(blines[1:]).strip()

        def grab(pat):
            m = re.search(pat, body, re.I | re.M)
            return clean_md_inline(m.group(1)) if m else ""

        hero = grab(r"(?:正例|Hero|锚点)[^：:\n]*[：:]\s*(.+)")
        anti = grab(r"(?:反例|Anti)[^：:\n]*[：:]\s*(.+)")
        personas.append({
            "id": pid,
            "name": name,
            "tier": "Holdout" if is_holdout else "Val",
            "context": grab(r"(?:场景|触发|消费|使用)[^：:\n]*[：:]\s*(.+)"),
            "radar": grab(r"(?:雷达|关注|挑刺)[^：:\n]*[：:]\s*(.+)"),
            "tone": grab(r"(?:风格|口吻)[^：:\n]*[：:]\s*(.+)"),
            "anchors": {"hero": hero, "anti": anti, "raw": clean_md_inline(f"{hero}\n{anti}")},
        })
    return personas


def load_personas(exp_dir: Path, ledger: dict) -> list[dict]:
    """Load and deduplicate personas by machine ID, merging latest metadata and ledger tiers."""
    by_id: dict[str, dict] = {}
    order: list[str] = []

    p_json = exp_dir / "personas.json"
    if p_json.exists():
        try:
            data = json.loads(p_json.read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else (data.get("personas") or [])
            for raw in items:
                pid, name, is_holdout = split_persona_label(raw.get("id") or raw.get("name") or "")
                if raw.get("name") and raw.get("id") and raw.get("name") != raw.get("id"):
                    name = clean_md_inline(raw["name"])
                if not pid:
                    continue
                if pid not in by_id:
                    order.append(pid)
                by_id[pid] = {
                    "id": pid,
                    "name": name,
                    "tier": raw.get("tier") or ("Holdout" if is_holdout else "Val"),
                    "context": clean_md_inline(raw.get("context") or ""),
                    "radar": clean_md_inline(raw.get("radar") or ""),
                    "tone": clean_md_inline(raw.get("tone") or ""),
                    "anchors": parse_anchors(raw.get("anchors") or "") if isinstance(raw.get("anchors"), str) else (raw.get("anchors") or {"hero": "", "anti": "", "raw": ""}),
                }
        except Exception:
            pass

    if not by_id:
        for md_file in sorted(exp_dir.glob("personas*.md")):
            for p in parse_personas_md(md_file.read_text(encoding="utf-8")):
                pid = p.get("id", "")
                if not pid:
                    continue
                if pid not in by_id:
                    order.append(pid)
                    by_id[pid] = p
                else:
                    cur = by_id[pid]
                    for k in ("name", "context", "radar", "tone"):
                        if p.get(k):
                            cur[k] = p[k]
                    if p.get("anchors", {}).get("raw"):
                        cur["anchors"] = p["anchors"]
                    cur["tier"] = p.get("tier") or cur.get("tier")

    rounds = ledger.get("rounds") or []
    if rounds:
        latest_split = rounds[-1].get("corpus_split") or {}
        val_set = set(latest_split.get("val") or [])
        holdout_set = set(latest_split.get("holdout") or [])
        for pid, p in by_id.items():
            if pid in holdout_set:
                p["tier"] = "Holdout"
            elif pid in val_set:
                p["tier"] = "Val"

    return [by_id[pid] for pid in order]


def normalize_review_key(stem: str) -> str:
    s = stem.lower().strip()
    s = re.sub(r"[-_]?review$", "", s)
    s = re.sub(r"^review[-_]?", "", s)
    if s in ("best", "final", "best-final"):
        return "BEST"
    m = re.match(r"^(v\d+(?:[-_][a-z0-9]+)?|r\d+)$", s)
    if m:
        return m.group(1).upper().replace("_", "-")
    return s.upper().replace("_", "-")


def load_reviews(exp_dir: Path) -> dict[str, dict]:
    reviews = {}
    for rf in sorted(exp_dir.glob("*review*.json")):
        try:
            data = json.loads(rf.read_text(encoding="utf-8"))
        except Exception:
            continue
        key = normalize_review_key(rf.stem)
        data["_file"] = rf.name
        reviews[key] = data
    return reviews


def normalize_state(raw: str) -> str:
    s = str(raw or "").lower().strip()
    if s in ("accept", "stay", "pass", "ok", "hooked", "listen"):
        return "accept"
    if s in ("friction", "skip", "hesitate", "warn", "background"):
        return "friction"
    if s in ("reject", "drop", "fail"):
        return "reject"
    return "unknown"


def normalize_review(rev: dict) -> dict:
    personas_out = []
    has_explicit_segments = any(
        bool(p.get("segments") or p.get("chunks") or p.get("steps"))
        for p in (rev.get("personas") or [])
    )
    for p in rev.get("personas") or []:
        sc = p.get("ssr_score") if p.get("ssr_score") is not None else p.get("ssr_mean")
        final_st = normalize_state(p.get("final_state") or "accept")
        segs = []
        raw_segs = p.get("segments") or p.get("chunks") or p.get("steps") or []
        if raw_segs:
            for idx, seg in enumerate(raw_segs, 1):
                segs.append({
                    "id": str(seg.get("id") or seg.get("segment") or seg.get("chunk") or f"S{idx}"),
                    "state": normalize_state(seg.get("state") or seg.get("action") or "accept"),
                    "reaction": clean_md_inline(seg.get("reaction") or seg.get("comment") or seg.get("reason") or ""),
                })
        else:
            skips = p.get("skipped_segments") or p.get("friction_steps") or []
            for sk in skips:
                segs.append({"id": str(sk), "state": "friction", "reaction": "中段遇阻/跳过"})
        raw_pid = str(p.get("id") or p.get("name") or "Persona")
        pid, _, _ = split_persona_label(raw_pid)
        personas_out.append({
            "id": pid,
            "ssr_score": round(float(sc), 2) if sc is not None else None,
            "final_state": final_st,
            "skipped_segments": p.get("skipped_segments") or p.get("friction_steps") or [],
            "summary_critique": clean_md_inline(p.get("summary_critique") or p.get("overall_reaction") or p.get("reaction") or ""),
            "segments": segs,
        })
    scores = [p["ssr_score"] for p in personas_out if p["ssr_score"] is not None]
    mean_ssr = round(sum(scores) / len(scores), 2) if scores else None
    kept = sum(1 for p in personas_out if p["final_state"] == "accept")
    ret_pct = round(100.0 * kept / len(personas_out), 1) if personas_out else None
    mid_skips = sum(len(p["skipped_segments"]) for p in personas_out)

    return {
        "file": rev.get("_file", ""),
        "artifact_sha256": rev.get("artifact_sha256") or "",
        "verdict": str(rev.get("verdict") or "PENDING").upper(),
        "framing_check": clean_md_inline(
            rev.get("framing_check") if isinstance(rev.get("framing_check"), str)
            else (json.dumps(rev.get("framing_check"), ensure_ascii=False) if rev.get("framing_check") else "")
        ),
        "hard_constraint_failures": [clean_md_inline(x) for x in (rev.get("hard_constraint_failures") or [])],
        "hallucinations": [clean_md_inline(x) for x in (rev.get("hallucinations") or [])],
        "continuity_slips": [clean_md_inline(x) for x in (rev.get("continuity_slips") or [])],
        "mean_ssr": mean_ssr,
        "retention_pct": ret_pct,
        "mid_skips": mid_skips,
        "has_explicit_segments": has_explicit_segments,
        "personas": personas_out,
        "top_fixes": rev.get("top_fixes") or [],
        "ab_comparison": rev.get("ab_comparison"),
    }


def format_ab_human(ab: dict | None) -> str:
    if not isinstance(ab, dict):
        return ""
    winner = str(ab.get("winner") or "").strip()
    votes = ab.get("votes")
    if isinstance(votes, dict):
        a = votes.get("A", 0)
        b = votes.get("B", 0)
        t = votes.get("tie", 0)
        if winner.upper() == "A":
            w_votes, l_votes = a, b
            w_label = "样本甲胜出"
        elif winner.upper() == "B":
            w_votes, l_votes = b, a
            w_label = "样本乙胜出"
        else:
            w_votes, l_votes = a, b
            w_label = "平局"
        score_str = f"{w_votes} 胜 {l_votes} 负" + (f" {t} 平" if t else "")
        return f"{w_label}（{score_str}）"
    return f"胜者：{winner}" if winner else ""


def build_payload(exp_dir: Path) -> dict:
    ledger_path = exp_dir / "ledger.json"
    ledger = {}
    if ledger_path.exists():
        try:
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        except Exception:
            ledger = {}

    personas = load_personas(exp_dir, ledger)
    raw_reviews = load_reviews(exp_dir)
    reviews = {k: normalize_review(v) for k, v in raw_reviews.items()}

    persona_name_map = {p["id"]: p["name"] for p in personas}
    for rev in reviews.values():
        for p in rev["personas"]:
            if p["id"] not in persona_name_map:
                persona_name_map[p["id"]] = fallback_human_name(p["id"])
                personas.append({
                    "id": p["id"],
                    "name": persona_name_map[p["id"]],
                    "tier": "Holdout" if re.match(r"^H\d+", p["id"], re.I) else "Val",
                    "context": "来自独立盲审收据",
                    "radar": "",
                    "tone": "",
                    "anchors": {"hero": "", "anti": "", "raw": ""},
                })

    best_ckpt_upper = str(ledger.get("best_checkpoint", "")).upper().replace("_", "-")
    rounds_out = []
    for r in ledger.get("rounds") or []:
        rid = str(r.get("round") or f"V{len(rounds_out)}")
        rid_upper = rid.upper().replace("_", "-")
        review_key = ""
        if rid_upper in reviews:
            review_key = rid_upper
        elif rid_upper == best_ckpt_upper and "BEST" in reviews:
            review_key = "BEST"
        rev = reviews.get(review_key) if review_key else None

        metrics = r.get("metrics") or {}
        ssr = rev["mean_ssr"] if (rev and rev["mean_ssr"] is not None) else metrics.get("ssr_mean")
        ledger_ssr = metrics.get("ssr_mean")
        ssr_note = ""
        if rev and rev["mean_ssr"] is not None and ledger_ssr is not None and abs(float(rev["mean_ssr"]) - float(ledger_ssr)) >= 0.02:
            ssr_note = f"按全员收据实算 {rev['mean_ssr']:.2f}（原账本记 {float(ledger_ssr):.2f}）"

        ret = rev["retention_pct"] if (rev and rev["retention_pct"] is not None) else metrics.get("retention_end_pct")
        mid_skips = rev["mid_skips"] if rev else metrics.get("mid_skips")

        hard_gate_ledger = metrics.get("hard_gate_pass")
        hard_fails_cnt = len(rev["hard_constraint_failures"]) if rev else 0
        hallucinations_cnt = len(rev["hallucinations"]) if rev else 0
        slips_cnt = len(rev["continuity_slips"]) if rev else 0
        hard_gate_pass = (hard_gate_ledger is not False) and (hard_fails_cnt == 0)

        ab_human = metrics.get("blind_vs_best")
        if not ab_human and rev and rev.get("ab_comparison"):
            ab_human = format_ab_human(rev["ab_comparison"])

        rounds_out.append({
            "round": rid,
            "base_checkpoint": r.get("base_checkpoint") or "—",
            "hypothesis": clean_md_inline(r.get("hypothesis") or ""),
            "single_change": clean_md_inline(r.get("single_change") or ""),
            "prior_art_studied": clean_md_inline(r.get("prior_art_studied") or ""),
            "randomness_injected": clean_md_inline(r.get("randomness_injected") or ""),
            "verdict": str(r.get("verdict") or "pending").lower(),
            "rolled_back_to": r.get("rolled_back_to") or "",
            "hard_gate_pass": hard_gate_pass,
            "hard_fails_cnt": hard_fails_cnt,
            "hallucinations_cnt": hallucinations_cnt,
            "slips_cnt": slips_cnt,
            "ssr_mean": round(float(ssr), 2) if ssr is not None else None,
            "ssr_note": ssr_note,
            "retention_end_pct": round(float(ret), 1) if ret is not None else None,
            "mid_skips": mid_skips,
            "blind_vs_best": ab_human or "—",
            "reflection": clean_md_inline(r.get("reflection") or ""),
            "review_key": review_key,
        })

    if not rounds_out and reviews:
        for k, rev in reviews.items():
            rounds_out.append({
                "round": k,
                "base_checkpoint": "—",
                "hypothesis": "尚未写入 ledger.json",
                "single_change": "",
                "prior_art_studied": "",
                "randomness_injected": "",
                "verdict": "keep" if rev["verdict"] == "PASS" else "pending",
                "rolled_back_to": "",
                "hard_gate_pass": len(rev["hard_constraint_failures"]) == 0,
                "hard_fails_cnt": len(rev["hard_constraint_failures"]),
                "hallucinations_cnt": len(rev["hallucinations"]),
                "slips_cnt": len(rev["continuity_slips"]),
                "ssr_mean": rev["mean_ssr"],
                "ssr_note": "",
                "retention_end_pct": rev["retention_pct"],
                "mid_skips": rev["mid_skips"],
                "blind_vs_best": format_ab_human(rev.get("ab_comparison")) or "—",
                "reflection": "",
                "review_key": k,
            })

    return {
        "project": ledger.get("project") or exp_dir.name,
        "exp_dir_name": exp_dir.name,
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "best_checkpoint": ledger.get("best_checkpoint") or (rounds_out[-1]["round"] if rounds_out else "—"),
        "patience_counter": ledger.get("patience_counter", 0),
        "personas": personas,
        "rounds": rounds_out,
        "reviews": reviews,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>__TITLE__ · Agent Iter Craft 实时看板</title>
<style>
  :root {
    --bg: #f7f7f5; --surface: #ffffff; --surface-2: #f1f0ec;
    --ink: #18181b; --muted: #52525b; --border: #e4e4e0;
    --ok: #15803d; --ok-bg: #dcfce7;
    --warn: #b45309; --warn-bg: #fef3c7;
    --err: #b91c1c; --err-bg: #fee2e2;
    --accent: #0f766e; --accent-bg: #ccfbf1;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC", system-ui, sans-serif;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #111214; --surface: #18191d; --surface-2: #22242a;
      --ink: #f4f4f5; --muted: #a1a1aa; --border: #2b2d35;
      --ok: #4ade80; --ok-bg: #14532d66;
      --warn: #fbbf24; --warn-bg: #78350f66;
      --err: #f87171; --err-bg: #7f1d1d66;
      --accent: #2dd4bf; --accent-bg: #134e4a66;
    }
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; max-width: 100%; overflow-x: hidden; font-family: var(--sans); background: var(--bg); color: var(--ink); line-height: 1.55; }
  .wrap { max-width: 1200px; width: 100%; margin: 0 auto; padding: 24px 20px 64px; }
  header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 12px; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 20px; }
  h1 { margin: 0; font-size: 22px; font-weight: 700; letter-spacing: -0.02em; overflow-wrap: anywhere; }
  .sub { font-size: 13px; color: var(--muted); margin-top: 4px; overflow-wrap: anywhere; }
  .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-size: 13px; color: var(--muted); }
  .controls label { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; user-select: none; padding: 8px 12px; min-height: 38px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); }
  .btn { cursor: pointer; border: 1px solid var(--border); background: var(--surface); color: var(--ink); padding: 8px 12px; min-height: 38px; border-radius: 6px; font-size: 13px; transition: background 0.15s, border-color 0.15s; }
  .btn:hover, .btn:focus-visible { background: var(--surface-2); border-color: var(--accent); outline: none; }
  .btn-sm { padding: 5px 10px; min-height: 32px; font-size: 12px; }
  .btn-active { background: var(--accent); color: #fff; border-color: var(--accent); }
  .btn-active:hover { background: var(--accent); color: #fff; opacity: 0.92; }

  .kpis { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; margin-bottom: 20px; }
  .kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; min-width: 0; }
  .kpi .k { font-size: 12px; color: var(--muted); }
  .kpi .v { font-size: 22px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
  .kpi .v.accent { color: var(--accent); }

  .tabs { display: flex; gap: 6px; border-bottom: 1px solid var(--border); margin-bottom: 20px; flex-wrap: wrap; }
  .tab { padding: 10px 16px; min-height: 44px; font-size: 14px; font-weight: 600; cursor: pointer; border: none; background: transparent; color: var(--muted); border-bottom: 2px solid transparent; transition: color 0.15s, border-color 0.15s; }
  .tab:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: 4px; }
  .tab.active { color: var(--ink); border-bottom-color: var(--accent); }
  .panel { display: none; }
  .panel.active { display: block; animation: fadeIn 0.14s ease-out; }
  @keyframes fadeIn { from { opacity: 0.6; transform: translateY(2px); } to { opacity: 1; transform: none; } }

  .card { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px 18px; margin-bottom: 16px; min-width: 0; max-width: 100%; }
  .card-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 10px; }
  .card h2 { margin: 0; font-size: 16px; font-weight: 600; }
  .card-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }

  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 10px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
  th { font-size: 12px; color: var(--muted); font-weight: 600; background: var(--surface-2); }
  tr:last-child td { border-bottom: none; }
  .th-link { cursor: pointer; transition: color 0.15s; }
  .th-link:hover, .th-link:focus-visible { color: var(--accent); outline: 2px solid var(--accent); outline-offset: -2px; }
  .role-jump { margin-top: 4px; display: block; padding: 0; border: none; background: transparent; color: var(--muted); font-size: 12px; text-align: left; cursor: pointer; line-height: 1.4; }
  .role-jump:hover, .role-jump:focus-visible { color: var(--accent); text-decoration: underline; outline: none; }
  .scroll-hint { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 12px; margin-bottom: 10px; border-radius: 6px; background: var(--surface-2); border: 1px solid var(--border); font-size: 12px; color: var(--muted); }
  .scroll-hint.hidden { display: none; }

  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap; }
  .b-ok { background: var(--ok-bg); color: var(--ok); }
  .b-warn { background: var(--warn-bg); color: var(--warn); }
  .b-err { background: var(--err-bg); color: var(--err); }
  .b-accent { background: var(--accent-bg); color: var(--accent); }
  .b-muted { background: var(--surface-2); color: var(--muted); }

  .round-pills { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
  .pill { padding: 8px 16px; min-height: 44px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface); color: var(--ink); font-size: 13px; font-weight: 600; cursor: pointer; transition: background 0.15s, border-color 0.15s, color 0.15s; }
  .pill:hover, .pill:focus-visible { border-color: var(--accent); outline: none; }
  .pill.active { background: var(--accent); color: #fff; border-color: var(--accent); }

  .matrix-cell { text-align: center; font-weight: 600; border-radius: 4px; padding: 4px 6px; font-size: 12px; }
  .pv-cell { min-width: 158px; max-width: 230px; font-size: 12px; line-height: 1.48; }
  .pv-best { background: color-mix(in srgb, var(--accent-bg) 42%, transparent); }
  .pv-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 4px; }
  .pv-score { font-weight: 700; font-family: var(--mono); font-size: 13px; }
  .pv-text { color: var(--muted); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .pv-cell.expanded .pv-text { display: block; -webkit-line-clamp: unset; overflow: visible; color: var(--ink); }
  .pv-toggle { margin-top: 4px; padding: 2px 0; border: none; background: transparent; color: var(--accent); font-size: 11px; font-weight: 600; cursor: pointer; }
  .pv-toggle:hover, .pv-toggle:focus-visible { text-decoration: underline; outline: none; }
  .pv-na { color: var(--muted); font-size: 12px; opacity: 0.72; }
  .pv-sticky { position: sticky; left: 0; background: var(--surface); z-index: 1; min-width: 164px; max-width: 196px; border-right: 1px solid var(--border); }
  thead .pv-sticky { background: var(--surface-2); z-index: 2; }

  .quote { background: var(--surface-2); border-left: 3px solid var(--accent); padding: 9px 12px; margin: 6px 0; border-radius: 4px; font-size: 13px; }
  .item-box { background: var(--surface-2); border: 1px solid var(--border); padding: 10px 12px; margin: 6px 0; border-radius: 6px; font-size: 13px; }
  .anchor-line { margin-bottom: 4px; }
  .anchor-tag { font-weight: 600; color: var(--ink); }
  .empty { color: var(--muted); font-size: 13px; padding: 20px 0; text-align: center; }
  .svg-wrap { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
  .svg-wrap svg { display: block; width: 100%; height: auto; }
  .scroll-x { overflow-x: auto; -webkit-overflow-scrolling: touch; max-width: 100%; }
  .small { font-size: 12px; color: var(--muted); }
  .row-link { cursor: pointer; transition: background 0.12s; }
  .row-link:hover, .row-link:focus-visible { background: var(--surface-2); outline: 2px solid var(--accent); outline-offset: -2px; }

  @media (max-width: 900px) {
    .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .kpi:first-child { grid-column: 1 / -1; }
  }
  @media (max-width: 640px) {
    .wrap { padding: 14px 12px 48px; }
    h1 { font-size: 18px; }
    .controls label, .btn { min-height: 44px; }
    .card { padding: 14px 12px; }
    .kpi { padding: 12px 12px; }
    .kpi .v { font-size: 19px; }
    .svg-wrap svg { width: auto; min-width: 560px; }
    .pv-sticky { min-width: 112px; max-width: 124px; font-size: 12px; }
    .pv-cell { min-width: 148px; max-width: 200px; }
    th, td { padding: 8px 8px; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1 id="proj-title"></h1>
      <div class="sub" id="proj-meta"></div>
    </div>
    <div class="controls">
      <label><input type="checkbox" id="auto-refresh" /> 每 10 秒自动刷新</label>
      <button class="btn" onclick="location.reload()">立即刷新</button>
    </div>
  </header>

  <section class="kpis" id="kpi-grid"></section>

  <nav class="tabs" role="tablist">
    <button class="tab active" role="tab" data-tab="overview">演进曲线与每轮实况</button>
    <button class="tab" role="tab" data-tab="personas">评审角色面板（提前审尺子）</button>
    <button class="tab" role="tab" data-tab="detail">逐轮 × 逐部分评价与吐槽</button>
  </nav>

  <section class="panel active" id="panel-overview">
    <div class="card">
      <div class="card-head">
        <h2>综合评分演进曲线（1–5 分制语义锚点盲审均分）</h2>
        <span class="small">青色 ★ = 当前最佳版本 · 黄色 = 硬门禁未过 · 红色 = 已回滚</span>
      </div>
      <div class="svg-wrap" id="trend-chart"></div>
    </div>
    <div class="card">
      <div class="card-head">
        <h2>角色 × 版本 评价总表</h2>
        <div class="card-actions">
          <button class="btn btn-sm btn-active" id="btn-mode-all" type="button">全部版本</button>
          <button class="btn btn-sm" id="btn-mode-compare" type="button">首版 vs 最佳版</button>
          <button class="btn btn-sm" id="btn-expand-all" type="button">展开全部吐槽</button>
        </div>
      </div>
      <div class="small" style="margin-bottom:10px;">横向对比每位角色在各版本的打分与反馈；点击任意格子下方的「展开全文」可查看完整吐槽，点击版本列头直达该轮明细。</div>
      <div class="scroll-hint hidden" id="matrix-scroll-hint"></div>
      <div class="scroll-x" id="persona-version-matrix"></div>
    </div>
    <div class="card">
      <div class="card-head">
        <h2>每轮迭代实况账本</h2>
        <span class="small">点击任意轮次可跳转至该轮盲审明细</span>
      </div>
      <div class="scroll-x" id="ledger-table"></div>
    </div>
  </section>

  <section class="panel" id="panel-personas">
    <div class="card">
      <div class="card-head">
        <h2>当前启用的评审角色画像（共 <span id="persona-count">0</span> 位）</h2>
      </div>
      <div class="small" style="margin-bottom:12px;">建议在 V0/V1 阶段先看这张表：如果漏了关键用户视角、或者正反例锚点太虚，立刻喊停校准尺子。「基准验证 Val」用于每轮回归验证，「未见泛化 Holdout」用于防过拟合盲考。</div>
      <div class="scroll-x" id="persona-table"></div>
    </div>
  </section>

  <section class="panel" id="panel-detail">
    <div class="round-pills" id="round-pills"></div>
    <div id="round-detail-body"></div>
  </section>
</div>

<script id="dashboard-data" type="application/json">__JSON_DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById("dashboard-data").textContent);

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

const PERSONA_MAP = {};
for (const p of (DATA.personas || [])) {
  PERSONA_MAP[p.id] = p;
}
function personaName(pid) {
  const m = PERSONA_MAP[pid];
  return (m && m.name) ? m.name : pid;
}
function tierBadge(tier) {
  if (!tier) return "";
  const isHoldout = String(tier).toLowerCase().includes("holdout");
  return isHoldout
    ? `<span class="badge b-accent">未见泛化 Holdout</span>`
    : `<span class="badge b-muted">基准验证 Val</span>`;
}
function formatAb(ab) {
  if (!ab || typeof ab !== "object") return "";
  const w = String(ab.winner || "").toUpperCase();
  const v = ab.votes;
  if (v && typeof v === "object") {
    const a = v.A ?? 0, b = v.B ?? 0, t = v.tie ?? 0;
    const wLabel = w === "A" ? "样本甲胜出" : (w === "B" ? "样本乙胜出" : "平局");
    const winN = w === "B" ? b : a;
    const loseN = w === "B" ? a : b;
    return `${wLabel}（${winN} 胜 ${loseN} 负${t ? ` ${t} 平` : ""}）`;
  }
  return w ? `胜出方：${w}` : "";
}

// Auto-refresh persistence
const arBox = document.getElementById("auto-refresh");
let arTimer = null;
if (localStorage.getItem("aic_auto_refresh") === "1") {
  arBox.checked = true;
  arTimer = setInterval(() => location.reload(), 10000);
}
arBox.addEventListener("change", () => {
  localStorage.setItem("aic_auto_refresh", arBox.checked ? "1" : "0");
  if (arBox.checked) arTimer = setInterval(() => location.reload(), 10000);
  else if (arTimer) clearInterval(arTimer);
});

// Header & KPIs (clean human summary, zero snake_case path leak)
document.getElementById("proj-title").textContent = DATA.project;
const rounds = DATA.rounds || [];
const holdoutCnt = (DATA.personas || []).filter(p => String(p.tier || "").toLowerCase().includes("holdout")).length;
const metaParts = [
  `最近更新：${DATA.updated_at}`,
  `共 ${rounds.length} 轮迭代`,
  `${(DATA.personas || []).length} 位评审角色${holdoutCnt ? `（含 ${holdoutCnt} 位未见泛化）` : ""}`,
];
document.getElementById("proj-meta").textContent = metaParts.join(" · ");
const bestR = rounds.find(r => r.round.toUpperCase() === String(DATA.best_checkpoint).toUpperCase()) || rounds[rounds.length - 1];
const discards = rounds.filter(r => r.verdict === "discard" || r.verdict === "ablate").length;
const kpis = [
  { k: "当前最佳版本", v: DATA.best_checkpoint || "—", cls: "accent" },
  { k: "最佳综合评分（满分 5.0）", v: bestR && bestR.ssr_mean != null ? `${bestR.ssr_mean.toFixed(2)} / 5.0` : "—", cls: "" },
  { k: "最佳认可 / 留存率", v: bestR && bestR.retention_end_pct != null ? bestR.retention_end_pct + "%" : "—", cls: "" },
  { k: "累计轮次 / 回滚次数", v: `${rounds.length} 轮 / ${discards} 次回滚`, cls: "" },
  { k: "早停计数（连续无提升）", v: `${DATA.patience_counter ?? 0} 轮`, cls: "" },
];
document.getElementById("kpi-grid").innerHTML = kpis.map(x =>
  `<div class="kpi"><div class="k">${esc(x.k)}</div><div class="v ${x.cls}">${esc(x.v)}</div></div>`
).join("");

// Build chronologically ordered round-review columns
const ORDERED_COLS = [];
for (const r of rounds) {
  if (r.review_key && DATA.reviews[r.review_key] && !ORDERED_COLS.some(c => c.key === r.review_key)) {
    ORDERED_COLS.push({
      key: r.review_key,
      label: r.round,
      verdict: r.verdict,
      hard_gate_pass: r.hard_gate_pass,
      hard_fails_cnt: r.hard_fails_cnt,
      hallucinations_cnt: r.hallucinations_cnt,
      slips_cnt: r.slips_cnt,
      ssr_note: r.ssr_note || "",
    });
  }
}
for (const k of Object.keys(DATA.reviews || {})) {
  if (!ORDERED_COLS.some(c => c.key === k)) {
    const rev = DATA.reviews[k];
    ORDERED_COLS.push({
      key: k,
      label: k,
      verdict: (rev.verdict || "").toLowerCase(),
      hard_gate_pass: (rev.hard_constraint_failures || []).length === 0,
      hard_fails_cnt: (rev.hard_constraint_failures || []).length,
      hallucinations_cnt: (rev.hallucinations || []).length,
      slips_cnt: (rev.continuity_slips || []).length,
      ssr_note: "",
    });
  }
}

const bestCol = ORDERED_COLS.find(c => c.label.toUpperCase() === String(DATA.best_checkpoint || "").toUpperCase() || c.key === "BEST");
let activeReviewKey = bestCol ? bestCol.key : (ORDERED_COLS[ORDERED_COLS.length - 1]?.key || "");

// Full URL Hash + History Sync: supports #overview, #personas, #detail, #detail/<roundKey>
function parseHash() {
  const raw = decodeURIComponent(location.hash.replace(/^#/, ""));
  if (!raw) return { tab: "overview", rk: "" };
  const parts = raw.split("/");
  const tab = ["overview", "personas", "detail"].includes(parts[0]) ? parts[0] : "overview";
  const rk = parts[1] || "";
  return { tab, rk };
}

function resolveReviewKey(token) {
  if (!token) return activeReviewKey;
  const upper = token.toUpperCase();
  const byKey = ORDERED_COLS.find(c => c.key.toUpperCase() === upper || c.label.toUpperCase() === upper);
  return byKey ? byKey.key : activeReviewKey;
}

function navigate(tab, rk = "", push = true) {
  if (rk) activeReviewKey = resolveReviewKey(rk);
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.id === "panel-" + tab));
  if (tab === "detail") {
    renderRoundPills();
    renderRoundDetail();
  }
  const activeCol = ORDERED_COLS.find(c => c.key === activeReviewKey);
  const hashTarget = tab === "detail" && activeCol
    ? `#detail/${encodeURIComponent(activeCol.label)}`
    : `#${tab}`;
  if (push && location.hash !== hashTarget) {
    history.pushState({ tab, rk: activeReviewKey }, "", hashTarget);
  }
}

document.querySelectorAll(".tab").forEach(b => b.addEventListener("click", () => navigate(b.dataset.tab, "", true)));
window.addEventListener("popstate", () => {
  const st = parseHash();
  navigate(st.tab, st.rk, false);
});

// Matrix view state (all vs first-vs-best, expand-all toggle)
let matrixMode = "all";
let expandAllCells = false;

function renderPersonaVersionMatrix() {
  const el = document.getElementById("persona-version-matrix");
  if (!ORDERED_COLS.length) {
    el.innerHTML = `<div class="empty">尚无盲审收据，完成 V0 盲审后自动生成「角色 × 版本」总表。</div>`;
    return;
  }

  let colsToShow = ORDERED_COLS;
  if (matrixMode === "compare" && ORDERED_COLS.length > 2) {
    const firstCol = ORDERED_COLS[0];
    const targetBest = bestCol || ORDERED_COLS[ORDERED_COLS.length - 1];
    colsToShow = firstCol.key === targetBest.key ? [firstCol] : [firstCol, targetBest];
  }

  const allPids = [];
  for (const p of (DATA.personas || [])) {
    if (!allPids.includes(p.id)) allPids.push(p.id);
  }
  for (const col of colsToShow) {
    for (const p of (DATA.reviews[col.key].personas || [])) {
      if (!allPids.includes(p.id)) allPids.push(p.id);
    }
  }
  if (!allPids.length) {
    el.innerHTML = `<div class="empty">盲审收据中暂无角色评分。</div>`;
    return;
  }

  const bestUpper = String(DATA.best_checkpoint || "").toUpperCase();
  const headerCells = colsToShow.map(c => {
    const rev = DATA.reviews[c.key];
    const isBest = c.label.toUpperCase() === bestUpper || c.key === "BEST";
    const ssrTxt = rev.mean_ssr != null ? `${rev.mean_ssr.toFixed(2)} 分` : "";
    const retTxt = rev.retention_pct != null ? `${rev.retention_pct}% 认可` : "";
    const badges = [];
    if (isBest) badges.push(`<span class="badge b-accent">最佳</span>`);
    if (c.verdict === "discard" || c.verdict === "ablate") badges.push(`<span class="badge b-err">已回滚</span>`);
    if (c.hard_gate_pass === false) badges.push(`<span class="badge b-err">硬门禁未过</span>`);
    const issues = (c.hallucinations_cnt || 0) + (c.slips_cnt || 0);
    if (issues > 0) badges.push(`<span class="badge b-warn">${issues}处硬伤</span>`);
    return `<th class="th-link ${isBest ? "pv-best" : ""}" data-jump-rk="${esc(c.key)}" tabindex="0" role="button" aria-label="查看 ${esc(c.label)} 盲审明细">
      <div><strong>${esc(c.label)}</strong> ${badges.join(" ")}</div>
      <div class="small">${esc([ssrTxt, retTxt].filter(Boolean).join(" · "))}</div>
    </th>`;
  }).join("");

  const bodyRows = allPids.map(pid => {
    const meta = PERSONA_MAP[pid] || {};
    const roleHint = meta.radar || meta.context || "";
    const cells = colsToShow.map(c => {
      const isBest = c.label.toUpperCase() === bestUpper || c.key === "BEST";
      const p = (DATA.reviews[c.key].personas || []).find(x => x.id === pid);
      if (!p) {
        return `<td class="pv-cell ${isBest ? "pv-best" : ""}"><span class="pv-na">本轮尚未引入</span></td>`;
      }
      const stCls = p.final_state === "accept" ? "b-ok" : (p.final_state === "friction" ? "b-warn" : "b-err");
      const stLbl = p.final_state === "accept" ? "认可" : (p.final_state === "friction" ? "遇阻" : "放弃");
      const skipBadge = (p.skipped_segments || []).length ? `<span class="badge b-warn">跳过 ${p.skipped_segments.length} 处</span>` : "";
      const txt = p.summary_critique || ((p.segments || []).map(s => `[${s.id}] ${s.reaction}`).join(" "));
      const needsToggle = txt.length > 36;
      const expCls = expandAllCells ? "expanded" : "";
      return `<td class="pv-cell ${isBest ? "pv-best" : ""} ${expCls}">
        <div class="pv-head">
          <span class="pv-score">${p.ssr_score != null ? p.ssr_score.toFixed(2) : "—"}</span>
          <span><span class="badge ${stCls}">${stLbl}</span> ${skipBadge}</span>
        </div>
        <div class="pv-text">${esc(txt || "—")}</div>
        ${needsToggle ? `<button type="button" class="pv-toggle" aria-expanded="${expandAllCells ? "true" : "false"}">${expandAllCells ? "收起" : "展开全文"}</button>` : ""}
      </td>`;
    }).join("");
    return `<tr>
      <td class="pv-sticky">
        <strong>${esc(personaName(pid))}</strong>
        ${meta.tier ? `<div style="margin-top:4px;">${tierBadge(meta.tier)}</div>` : ""}
        ${roleHint ? `<button type="button" class="role-jump" data-jump-personas="1" aria-label="查看 ${esc(personaName(pid))} 完整画像">${esc(roleHint.slice(0, 40))}${roleHint.length > 40 ? "…（查看画像）" : ""}</button>` : ""}
      </td>
      ${cells}
    </tr>`;
  }).join("");

  el.innerHTML = `<table><thead><tr>
    <th class="pv-sticky">评审角色与定位</th>
    ${headerCells}
  </tr></thead><tbody>${bodyRows}</tbody></table>`;

  el.querySelectorAll(".pv-toggle").forEach(btn => {
    btn.addEventListener("click", () => {
      const td = btn.closest("td");
      const isExp = td.classList.toggle("expanded");
      btn.setAttribute("aria-expanded", isExp ? "true" : "false");
      btn.textContent = isExp ? "收起" : "展开全文";
    });
  });
  el.querySelectorAll("[data-jump-rk]").forEach(th => {
    const go = () => navigate("detail", th.dataset.jumpRk, true);
    th.addEventListener("click", go);
    th.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
  el.querySelectorAll("[data-jump-personas]").forEach(btn => {
    btn.addEventListener("click", () => navigate("personas", "", true));
  });

  // Auto-scroll right so the latest/best column is immediately visible, with explicit left-scroll affordance for earlier/failed rounds
  const hintEl = document.getElementById("matrix-scroll-hint");
  if (matrixMode === "all" && el.scrollWidth > el.clientWidth + 4) {
    el.scrollLeft = el.scrollWidth - el.clientWidth;
    const failedEarly = colsToShow.filter(c => c.hard_gate_pass === false || c.verdict === "discard").map(c => c.label);
    const failTxt = failedEarly.length ? `（含异常轮次：${failedEarly.join("、")}）` : "";
    hintEl.innerHTML = `<span>← 当前已定位至最新最佳列，左侧可滑动查看早期演进${esc(failTxt)}</span>
      <button type="button" class="btn btn-sm" id="btn-scroll-start">回到 ${esc(colsToShow[0].label)} 起点</button>`;
    hintEl.classList.remove("hidden");
    document.getElementById("btn-scroll-start").addEventListener("click", () => {
      el.scrollTo({ left: 0, behavior: "smooth" });
    });
  } else {
    hintEl.classList.add("hidden");
  }
}

document.getElementById("btn-mode-all").addEventListener("click", () => {
  matrixMode = "all";
  document.getElementById("btn-mode-all").classList.add("btn-active");
  document.getElementById("btn-mode-compare").classList.remove("btn-active");
  renderPersonaVersionMatrix();
});
document.getElementById("btn-mode-compare").addEventListener("click", () => {
  matrixMode = "compare";
  document.getElementById("btn-mode-compare").classList.add("btn-active");
  document.getElementById("btn-mode-all").classList.remove("btn-active");
  renderPersonaVersionMatrix();
});
document.getElementById("btn-expand-all").addEventListener("click", () => {
  expandAllCells = !expandAllCells;
  const btn = document.getElementById("btn-expand-all");
  btn.textContent = expandAllCells ? "折叠全部吐槽" : "展开全部吐槽";
  btn.classList.toggle("btn-active", expandAllCells);
  renderPersonaVersionMatrix();
});

// SVG Trend Chart (clean left/right plot margins so V0 label never collides with Y-axis ticks)
function renderChart() {
  const pts = rounds.filter(r => r.ssr_mean != null);
  const el = document.getElementById("trend-chart");
  if (!pts.length) { el.innerHTML = `<div class="empty">尚无评分数据，首轮盲审完成后自动绘制曲线。</div>`; return; }
  const W = Math.max(680, pts.length * 105 + 140), H = 196, padL = 56, padR = 36, plotInsetL = 32, plotInsetR = 26, padT = 26, padB = 34;
  const plotW = W - padL - padR - plotInsetL - plotInsetR;
  const xStep = pts.length > 1 ? plotW / (pts.length - 1) : 0;
  const yOf = s => padT + (5.0 - Math.max(1.0, Math.min(5.0, s))) / 4.0 * (H - padT - padB);

  let grid = "";
  for (let s = 1; s <= 5; s++) {
    const y = yOf(s);
    grid += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="${s===3?'4,4':'none'}" />`;
    grid += `<text x="${padL - 10}" y="${y + 4}" text-anchor="end" font-size="11" fill="var(--muted)">${s}.0</text>`;
  }
  const coords = pts.map((r, i) => ({ x: pts.length > 1 ? padL + plotInsetL + i * xStep : W / 2, y: yOf(r.ssr_mean), r }));
  const poly = coords.map(c => `${c.x},${c.y}`).join(" ");
  let dots = "";
  for (const c of coords) {
    const isBest = c.r.round.toUpperCase() === String(DATA.best_checkpoint).toUpperCase();
    const color = c.r.verdict === "discard" ? "var(--err)" : (c.r.hard_gate_pass === false ? "var(--warn)" : (isBest ? "var(--accent)" : "var(--ok)"));
    dots += `<circle cx="${c.x}" cy="${c.y}" r="${isBest ? 7 : 5}" fill="${color}" stroke="var(--surface)" stroke-width="2" />`;
    dots += `<text x="${c.x}" y="${c.y - 11}" text-anchor="middle" font-size="12" font-weight="700" fill="var(--ink)">${c.r.ssr_mean.toFixed(2)}${isBest ? " ★" : ""}</text>`;
    dots += `<text x="${c.x}" y="${H - 10}" text-anchor="middle" font-size="12" fill="var(--muted)">${esc(c.r.round)}</text>`;
  }
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="综合评分演进曲线">
    ${grid}
    ${coords.length > 1 ? `<polyline fill="none" stroke="var(--accent)" stroke-width="2.5" points="${poly}" />` : ""}
    ${dots}
  </svg>`;
}

// Ledger Table
function renderLedger() {
  const el = document.getElementById("ledger-table");
  if (!rounds.length) { el.innerHTML = `<div class="empty">尚无迭代记录。</div>`; return; }
  const verdictLabels = { keep: "晋升保留", discard: "回滚丢弃", ablate: "消融拆解", adjust: "局部调整", pending: "进行中" };
  const rows = rounds.map(r => {
    const vCls = r.verdict === "keep" ? "b-ok" : (r.verdict === "discard" || r.verdict === "ablate" ? "b-err" : "b-warn");
    const rb = r.rolled_back_to ? `<div class="small">回滚至 ${esc(r.rolled_back_to)}</div>` : "";
    const gateBadge = r.hard_gate_pass === false
      ? `<span class="badge b-err">未过（${r.hard_fails_cnt}项）</span>`
      : `<span class="badge b-ok">通过</span>`;
    const issueNote = (r.hallucinations_cnt || r.slips_cnt)
      ? `<div class="small" style="color:var(--warn);margin-top:3px;">幻觉 ${r.hallucinations_cnt} · 穿帮 ${r.slips_cnt}</div>` : "";
    const extra = [r.prior_art_studied ? `外部借鉴：${r.prior_art_studied}` : "", r.randomness_injected ? `随机视角：${r.randomness_injected}` : ""].filter(Boolean).join("<br>");
    const ssrNoteHtml = r.ssr_note ? `<div class="small" style="margin-top:2px;">${esc(r.ssr_note)}</div>` : "";
    const rowCls = r.review_key ? "row-link" : "";
    const rowAttr = r.review_key ? `data-jump-rk="${esc(r.review_key)}" tabindex="0" role="button" aria-label="查看 ${esc(r.round)} 盲审明细"` : "";
    return `<tr class="${rowCls}" ${rowAttr}>
      <td><strong>${esc(r.round)}</strong><div class="small">基线：${esc(r.base_checkpoint)}</div></td>
      <td>${esc(r.single_change || r.hypothesis)}${extra ? `<div class="small" style="margin-top:4px;">${extra}</div>` : ""}</td>
      <td>${gateBadge}${issueNote}</td>
      <td><strong>${r.ssr_mean != null ? r.ssr_mean.toFixed(2) : "—"}</strong>${ssrNoteHtml}</td>
      <td>${r.retention_end_pct != null ? r.retention_end_pct + "%" : "—"}</td>
      <td>${esc(r.blind_vs_best)}</td>
      <td><span class="badge ${vCls}">${esc(verdictLabels[r.verdict] || r.verdict)}</span>${rb}</td>
      <td class="small">${esc(r.reflection)}</td>
    </tr>`;
  }).join("");
  el.innerHTML = `<table><thead><tr>
    <th>轮次</th><th>本轮唯一改动与借鉴</th><th>硬门禁</th><th>综合分</th><th>认可率</th><th>随机 A/B</th><th>决策</th><th>诚实反思</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
  el.querySelectorAll("tr[data-jump-rk]").forEach(tr => {
    const go = () => navigate("detail", tr.dataset.jumpRk, true);
    tr.addEventListener("click", go);
    tr.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
}

// Personas Table
document.getElementById("persona-count").textContent = (DATA.personas || []).length;
function renderPersonas() {
  const el = document.getElementById("persona-table");
  const ps = DATA.personas || [];
  if (!ps.length) { el.innerHTML = `<div class="empty">尚未生成角色画像（personas.md / personas.json）。</div>`; return; }
  const rows = ps.map(p => {
    const a = p.anchors || {};
    let anchorHtml = "—";
    if (a.hero || a.anti) {
      anchorHtml = [
        a.hero ? `<div class="anchor-line"><span class="anchor-tag">正例标杆：</span>${esc(a.hero)}</div>` : "",
        a.anti ? `<div class="anchor-line"><span class="anchor-tag">反例避雷：</span>${esc(a.anti)}</div>` : "",
      ].join("");
    } else if (a.raw) {
      anchorHtml = esc(a.raw);
    }
    return `<tr>
      <td><strong>${esc(p.name)}</strong>${p.tier ? `<div style="margin-top:4px;">${tierBadge(p.tier)}</div>` : ""}</td>
      <td>${esc(p.context || "—")}</td>
      <td>${esc(p.radar || "—")}</td>
      <td class="small">${anchorHtml}</td>
    </tr>`;
  }).join("");
  el.innerHTML = `<table><thead><tr>
    <th>评审角色与分层</th><th>使用场景与弃用触发器</th><th>专属挑刺雷达</th><th>正 / 反例锚点</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
}

// Per-Round x Per-Segment Evaluation Matrix
function renderRoundPills() {
  const el = document.getElementById("round-pills");
  if (!ORDERED_COLS.length) { el.innerHTML = `<div class="empty">尚无独立盲审收据（*review*.json）。</div>`; return; }
  const bestUpper = String(DATA.best_checkpoint || "").toUpperCase();
  el.innerHTML = ORDERED_COLS.map(c => {
    const isBest = c.label.toUpperCase() === bestUpper || c.key === "BEST";
    return `<button type="button" class="pill ${c.key === activeReviewKey ? "active" : ""}" data-rk="${esc(c.key)}">${esc(c.label)}${isBest ? " ★" : ""}</button>`;
  }).join("");
  el.querySelectorAll(".pill").forEach(b => b.addEventListener("click", () => {
    navigate("detail", b.dataset.rk, true);
  }));
}

function stateBadge(st) {
  if (st === "accept") return `<span class="badge b-ok">认可/继续</span>`;
  if (st === "friction") return `<span class="badge b-warn">遇阻/跳过</span>`;
  if (st === "reject") return `<span class="badge b-err">拒绝/放弃</span>`;
  return `<span class="badge b-muted">—</span>`;
}

function renderRoundDetail() {
  const el = document.getElementById("round-detail-body");
  const rev = (DATA.reviews || {})[activeReviewKey];
  if (!rev) { el.innerHTML = `<div class="empty">请选择一个已完成盲审的轮次。</div>`; return; }

  const activeCol = ORDERED_COLS.find(c => c.key === activeReviewKey);
  const displayRound = activeCol ? activeCol.label : activeReviewKey;

  const segIds = [];
  for (const p of rev.personas) {
    for (const s of p.segments || []) {
      if (!segIds.includes(s.id)) segIds.push(s.id);
    }
  }

  const isPass = rev.verdict === "PASS";
  const vCls = isPass ? "b-ok" : "b-err";
  const fixesHeading = isPass ? "本轮可进一步打磨项（已达放行门槛）" : "本轮 Top 致命返工项";
  const topFixesHtml = (rev.top_fixes || []).map(f =>
    `<div class="item-box"><strong>${esc(f.location || "定位")}</strong>：${esc(f.issue || f)} ${f.suggestion ? `<div class="small" style="margin-top:4px;">建议：${esc(f.suggestion)}</div>` : ""}</div>`
  ).join("") || `<div class="small">无待返工项。</div>`;

  const matrixRows = rev.personas.map(p => {
    const segMap = Object.fromEntries((p.segments || []).map(s => [s.id, s]));
    const segCells = segIds.map(sid => {
      const s = segMap[sid];
      if (!s) {
        return rev.has_explicit_segments
          ? `<td class="matrix-cell"><span class="small">未覆盖</span></td>`
          : `<td class="matrix-cell"><span class="badge b-ok">通过</span></td>`;
      }
      return `<td class="matrix-cell">${stateBadge(s.state)}</td>`;
    }).join("");
    const skipTxt = (p.skipped_segments || []).length ? `<div class="small" style="color:var(--warn);">跳过/遇阻：${esc(p.skipped_segments.join("、"))}</div>` : "";
    return `<tr>
      <td><strong>${esc(personaName(p.id))}</strong></td>
      <td><strong>${p.ssr_score != null ? p.ssr_score.toFixed(2) : "—"}</strong></td>
      <td>${stateBadge(p.final_state)}${skipTxt}</td>
      ${segCells}
      <td>${esc(p.summary_critique)}</td>
    </tr>`;
  }).join("");

  const perSegQuotes = rev.personas.filter(p => (p.segments || []).some(s => s.reaction)).map(p => `
    <div style="margin-bottom:12px;">
      <strong>${esc(personaName(p.id))}</strong>（${p.ssr_score != null ? p.ssr_score.toFixed(2) + " 分" : "—"}）
      ${p.segments.filter(s => s.reaction).map(s => `<div class="item-box">[${esc(s.id)}] ${stateBadge(s.state)} ${esc(s.reaction)}</div>`).join("")}
    </div>
  `).join("");

  const abText = formatAb(rev.ab_comparison);
  const abRationale = (rev.ab_comparison && rev.ab_comparison.rationale) ? rev.ab_comparison.rationale : "";
  const ssrNoteHtml = (activeCol && activeCol.ssr_note) ? ` · <span style="color:var(--warn);">${esc(activeCol.ssr_note)}</span>` : "";

  el.innerHTML = `
    <div class="card">
      <h2>${esc(displayRound)} 独立盲审总览 <span class="badge ${vCls}">${isPass ? "通过" : "未通过"}</span></h2>
      <div class="small" style="margin-bottom:10px;">
        综合评分：<strong>${rev.mean_ssr != null ? rev.mean_ssr.toFixed(2) + " / 5.0" : "—"}</strong>${ssrNoteHtml} ·
        认可/留存：<strong>${rev.retention_pct != null ? rev.retention_pct + "%" : "—"}</strong> ·
        硬门禁失败：<strong>${rev.hard_constraint_failures.length}</strong> ·
        幻觉：<strong>${rev.hallucinations.length}</strong> ·
        前后穿帮：<strong>${rev.continuity_slips.length}</strong> ·
        防篡改校验：${rev.artifact_sha256 ? "已盖章" : "待盖章"}
      </div>
      ${rev.framing_check ? `<div class="quote"><strong>本质立意拷问</strong>：${esc(rev.framing_check)}</div>` : ""}
      ${abText ? `<div class="quote"><strong>随机 A/B 双盲对比</strong>：${esc(abText)}${abRationale ? ` — ${esc(abRationale)}` : ""}</div>` : ""}
      <h2 style="margin-top:14px;">${fixesHeading}</h2>
      ${topFixesHtml}
    </div>
    <div class="card">
      <h2>角色 × 部分评价矩阵</h2>
      <div class="scroll-x">
        <table><thead><tr>
          <th>评审角色</th><th>评分</th><th>终态</th>${segIds.map(id => `<th>${esc(id)}</th>`).join("")}<th>核心吐槽 / 总评</th>
        </tr></thead><tbody>${matrixRows}</tbody></table>
      </div>
    </div>
    ${perSegQuotes ? `<div class="card"><h2>逐部分原话吐槽明细</h2>${perSegQuotes}</div>` : ""}
  `;
}

// Initial render & hash restore
renderChart();
renderPersonaVersionMatrix();
renderLedger();
renderPersonas();
const initState = parseHash();
navigate(initState.tab, initState.rk, false);
</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Render live HTML dashboard for agent-iter-craft")
    ap.add_argument("--dir", required=True, help="Experiment directory containing ledger.json / personas / *review*.json")
    ap.add_argument("--out", default=None, help="Output HTML path (default: <dir>/dashboard.html)")
    ap.add_argument("--open", action="store_true", help="Open dashboard.html in the default browser (use once at kickoff so it is never buried in chat)")
    args = ap.parse_args()

    exp_dir = Path(args.dir).resolve()
    if not exp_dir.exists():
        print(f"DASHBOARD: FAIL — directory does not exist: {exp_dir}")
        return 1

    payload = build_payload(exp_dir)
    json_blob = json.dumps(payload, ensure_ascii=False).replace("</script>", "<\\/script>")
    rendered = (
        HTML_TEMPLATE
        .replace("__TITLE__", html.escape(payload["project"]))
        .replace("__JSON_DATA__", json_blob)
    )

    if "__TITLE__" in rendered or "__JSON_DATA__" in rendered:
        print("DASHBOARD: FAIL — unreplaced template placeholder detected")
        return 1

    out_path = Path(args.out).resolve() if args.out else (exp_dir / "dashboard.html")
    out_path.write_text(rendered, encoding="utf-8")
    if args.open:
        try:
            webbrowser.open(out_path.as_uri())
        except Exception:
            pass
    print(
        f"DASHBOARD: PASS — rounds={len(payload['rounds'])}, personas={len(payload['personas'])}, "
        f"reviews={len(payload['reviews'])}, file://{out_path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
