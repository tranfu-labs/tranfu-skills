#!/usr/bin/env python3
"""Unified, Self-Contained, DOM-Verified HTML Dashboard Renderer for agent-iter-craft.

Supports:
  1. Experiment directory mode (`--dir <exp-dir>` containing `ledger.json` + optional `rounds/<r>/` & `exploration.json`):
     - Pre-V0 Live Mode (`rounds: []`): 4-step pipeline stepper, honest "待 V0 首测" KPIs, Mission/Scope, Planned Personas, Exploration Brief.
     - Multi-Round Evolution Mode: 30-Second Executive Decision Strip + Ledger/Review Conflict Detection, Unified Top Master Agent Collaboration Topology (fixed Pre-V0 exploration bracket + round-synced production/blind-review bracket with dialogue drawer), 50-round scalable SVG (tick thinning + click + drag-brush filter), filterable/paginated ledger table with auto-hidden empty columns & collapsible reflections, Unified Persona Review Panel (Dual-Line Smooth-Accept vs Non-Reject Curve + merged Heatmap/SSR cards), In-Page Slide-Over Markdown/HTML/JSON Artifact Reader, and Subagent Evidence Gallery + Lightbox (with side-by-side benchmark compare).
  2. Single-round directory mode (`--dir <round-dir>` containing `review.json` or `panel_eval.json`):
     - Clean single-round drill-down without empty evolution chrome.

Built-in Node.js DOM verification validates real element existence, interactive round/filter/drawer flows, and zero template `undefined`/`NaN` leaks.
Zero external Python/JS dependencies (Python 3 standard library only).
"""
import argparse
import base64
import html
from html.parser import HTMLParser
import json
import math
import mimetypes
import re
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path


def esc(s: object) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def _gaussian_pmf(score: float) -> list[float]:
    vals = [math.exp(-((k - score) ** 2) / 0.45) for k in range(1, 6)]
    s = sum(vals) or 1.0
    return [round(v / s, 3) for v in vals]


STATE_NORM = {
    "accept": "accept", "hooked": "accept", "listen": "accept", "pass": "accept", "ok": "accept",
    "friction": "friction", "hesitate": "friction", "background": "friction", "warn": "friction",
    "reject": "reject", "drop": "reject", "skip": "reject", "fail": "reject",
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] Failed to parse {path}: {exc}", file=sys.stderr)
        return default


def _pick(obj: dict, *keys, default=None):
    """Return the first non-None (and non-empty string) value among alias keys."""
    if not isinstance(obj, dict):
        return default
    for k in keys:
        v = obj.get(k)
        if v is not None and v != "":
            return v
    return default


def _humanize_display_text(text: str) -> str:
    """Translate raw internal shorthand into plain Chinese for display only (never mutates JSON)."""
    s = str(text or "")
    if not s:
        return s
    s = re.sub(r"gate_verdict\s*=\s*PASS", "绝对准入通过", s, flags=re.IGNORECASE)
    s = re.sub(r"gate_verdict\s*=\s*FAIL", "绝对准入未通过", s, flags=re.IGNORECASE)
    s = re.sub(r"ssr_core\s*>=\s*", "综合体验分 ≥ ", s, flags=re.IGNORECASE)
    s = re.sub(r"Batch\s*0\s*[（(]\s*Dev\s*[）)]", "基础盲审组", s, flags=re.IGNORECASE)
    s = s.replace("全员 accept", "全员认可")
    return s


def _safe_float(v, default: float = 0.0) -> float:
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_int(v, default: int = 0) -> int:
    try:
        if isinstance(v, bool):
            return default
        f = float(v)
        return int(f) if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _utf8_slice_bytes(raw_bytes: bytes, limit: int) -> str:
    if limit <= 0:
        return ""
    chunk = raw_bytes[:limit]
    for trim in range(4):
        try:
            return (chunk[:-trim] if trim else chunk).decode("utf-8")
        except UnicodeDecodeError:
            continue
    return chunk.decode("utf-8", errors="replace")


def _strict_reconcile_gate(
    ledger_gate: str,
    ledger_hf: int | None,
    review_gate: str,
    review_hf: int | None,
) -> tuple[str, int]:
    """Strict-first reconciliation: FAIL > REVIEW > PASS and max defect count."""
    l_g = str(ledger_gate or "").upper()
    r_g = str(review_gate or "").upper()
    hf_vals = [_safe_int(x) for x in (ledger_hf, review_hf) if x is not None]
    strict_hf = max(hf_vals) if hf_vals else 0
    if "FAIL" in (l_g, r_g) or strict_hf > 0:
        strict_gate = "FAIL"
    elif "REVIEW" in (l_g, r_g):
        strict_gate = "REVIEW"
    elif "PASS" in (l_g, r_g):
        strict_gate = "PASS"
    else:
        strict_gate = l_g or r_g or "REVIEW"
    return strict_gate, strict_hf


def _first_sentence(text: str, max_len: int = 110) -> str:
    s = (text or "").strip()
    if not s:
        return ""
    for sep in ("。", "！", "？", "\n", ". "):
        idx = s.find(sep)
        if 0 < idx < max_len:
            return s[: idx + (1 if sep != "\n" else 0)].strip()
    return s[:max_len] + ("…" if len(s) > max_len else "")


_BARE_SEG_RE = re.compile(r"^S(\d+)$", re.IGNORECASE)
_SEG_PREFIX_RE = re.compile(r"^(S\d+)(?:[\s·:：.\-—]+(.+))?$", re.IGNORECASE)
_IMG_SEG_RE = re.compile(r"(?<![A-Za-z0-9])(S[1-9])(?![A-Za-z0-9])", re.IGNORECASE)


def _truncate_seg_title(title: str, max_chars: int = 12) -> str:
    t = re.sub(r"\s+", " ", (title or "").strip())
    if not t:
        return ""
    if len(t) <= max_chars:
        return t
    # Drop trailing parenthetical elaboration first if it helps stay concise
    no_paren = re.sub(r"[（(][^（）()]*[）)]\s*$", "", t).strip()
    if no_paren and len(no_paren) <= max_chars:
        return no_paren
    base = no_paren if len(no_paren) >= 4 else t
    if len(base) <= max_chars:
        return base
    cut = base[: max_chars - 1]
    for op, cl in (("「", "」"), ("『", "』"), ("（", "）"), ("(", ")"), ("【", "】")):
        if cut.count(op) > cut.count(cl):
            head = cut.rsplit(op, 1)[0]
            if len(head) >= 4:
                cut = head
    return cut.rstrip("「『（(【[、，,：:· -—") + "…"


def _clean_md_heading(raw_heading: str) -> tuple[str, str]:
    """Strip markdown syntax, leading numbers/codes/emoji. Returns (explicit_code_or_empty, full_clean_title)."""
    s = re.sub(r"^#+\s*", "", (raw_heading or "").strip())
    s = s.replace("`", "").replace("**", "").replace("__", "").strip()
    explicit_code = ""
    m_code = re.match(r"^(S\d+)\s*(?:[·:：.\-—]\s*|\s+)(.+)$", s, re.IGNORECASE)
    if m_code:
        explicit_code = m_code.group(1).upper()
        s = m_code.group(2).strip()
    else:
        # Strip leading emoji/symbols, Arabic numbers ("1. "), or Chinese numerals ("一、")
        s = re.sub(r"^[^\w\u4e00-\u9fff]+", "", s).strip()
        s = re.sub(r"^(?:\d+[.、)）]\s*|[一二三四五六七八九十]+[、.．]\s*)", "", s).strip()
        s = re.sub(r"^[^\w\u4e00-\u9fff「『（(]+", "", s).strip()
    return explicit_code, s


def _extract_md_segment_titles(base_dir: Path, artifact_relpath: str) -> dict[str, str]:
    """Parse top-level ## headings from a round's Markdown artifact inside base_dir."""
    if not artifact_relpath or not artifact_relpath.lower().endswith((".md", ".markdown")):
        return {}
    p = _safe_resolve(base_dir, artifact_relpath)
    if not p or not p.is_file():
        return {}
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return {}
    titles: dict[str, str] = {}
    in_code = False
    seq = 0
    for line in text.splitlines():
        st = line.strip()
        if st.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if st.startswith("## ") and not st.startswith("### "):
            explicit_code, clean_title = _clean_md_heading(st)
            if not clean_title:
                continue
            seq += 1
            code = explicit_code or f"S{seq}"
            if code not in titles:
                titles[code] = clean_title
    return titles


def _extract_text_segment_titles(*texts: str) -> dict[str, str]:
    """Fallback: scan single_change / hypothesis for 'S1 <title>' patterns."""
    titles: dict[str, str] = {}
    pat = re.compile(r"(?<![A-Za-z0-9])(S[1-9])(?:\s*[·:：\-—]\s*|\s+)([^\s，。；、,.;()（）/|+]{2,14})", re.IGNORECASE)
    for txt in texts:
        if not txt:
            continue
        for m in pat.finditer(str(txt)):
            code = m.group(1).upper()
            cand = m.group(2).strip()
            if code not in titles and cand:
                titles[code] = cand
    return titles


def _resolve_segment_metadata(
    cand: dict,
    explicit_titles: dict[str, str] | None = None,
    md_titles: dict[str, str] | None = None,
    text_titles: dict[str, str] | None = None,
) -> None:
    """Enrich candidate with readable segment_labels, segment_codes, and segment_tooltips."""
    exp_map = {str(k).upper().strip(): str(v).strip() for k, v in (explicit_titles or {}).items() if str(v or "").strip()}
    md_map = {str(k).upper().strip(): str(v).strip() for k, v in (md_titles or {}).items() if str(v or "").strip()}
    txt_map = {str(k).upper().strip(): str(v).strip() for k, v in (text_titles or {}).items() if str(v or "").strip()}

    raw_labels = list(cand.get("segment_labels") or [])
    personas = cand.get("personas") or []
    n_segs = len(raw_labels)
    if n_segs == 0 and personas:
        n_segs = max((len(p.get("segments") or []) for p in personas), default=0)
        raw_labels = [f"S{i + 1}" for i in range(n_segs)]

    codes: list[str] = []
    labels: list[str] = []
    tooltips: list[str] = []

    for si in range(n_segs):
        raw_id = str(raw_labels[si] if si < len(raw_labels) else f"S{si + 1}").strip()
        inline_title = ""
        for p in personas:
            segs = p.get("segments") or []
            if si < len(segs):
                t = str(segs[si].get("title") or segs[si].get("label") or "").strip()
                if t:
                    inline_title = t
                    break

        m_pref = _SEG_PREFIX_RE.match(raw_id)
        if m_pref:
            code = m_pref.group(1).upper()
            embedded_title = (m_pref.group(2) or "").strip()
        else:
            code = raw_id
            embedded_title = ""

        is_bare = bool(_BARE_SEG_RE.match(raw_id))
        full_title = ""
        if inline_title:
            full_title = inline_title
        elif embedded_title:
            full_title = embedded_title
        elif is_bare:
            full_title = exp_map.get(code) or md_map.get(code) or txt_map.get(code) or ""
        elif code in exp_map:
            full_title = exp_map[code]

        if full_title:
            short_title = _truncate_seg_title(full_title, max_chars=12)
            disp_label = f"{code} · {short_title}"
            tooltip = f"{code} · {full_title}"
        else:
            disp_label = raw_id
            tooltip = raw_id

        codes.append(code)
        labels.append(disp_label)
        tooltips.append(tooltip)

    cand["segment_codes"] = codes
    cand["segment_labels"] = labels
    cand["segment_tooltips"] = tooltips


def normalize_candidate(cid: str, raw: dict, default_label: str = "", default_group: str = "exp") -> dict:
    personas_in = raw.get("personas") or []
    norm_personas = []
    max_segs = 0

    for idx, p in enumerate(personas_in, 1):
        segs_raw = p.get("segments") or p.get("chunks") or p.get("chunk_responses") or []
        norm_segs = []
        for s_idx, s in enumerate(segs_raw, 1):
            raw_st = str(s.get("state") or s.get("action") or "friction").lower().strip()
            seg_obj = {
                "id": str(s.get("id") or s.get("chunk") or f"S{s_idx}"),
                "state": STATE_NORM.get(raw_st, "friction"),
                "reaction": str(s.get("reaction") or s.get("reason") or ""),
            }
            seg_title = str(s.get("title") or s.get("label") or "").strip()
            if seg_title:
                seg_obj["title"] = seg_title
            norm_segs.append(seg_obj)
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
        try:
            sc_f = float(sc if sc is not None else 3.0)
            sc = round(sc_f if math.isfinite(sc_f) else 3.0, 2)
        except (TypeError, ValueError):
            sc = 3.0

        raw_final = str(p.get("final_state") or norm_segs[-1]["state"]).lower().strip()
        pmf = p.get("ssr_pmf")
        if isinstance(pmf, list) and len(pmf) == 5:
            try:
                coerced = [float(x) for x in pmf]
                pmf = coerced if all(math.isfinite(x) for x in coerced) else _gaussian_pmf(sc)
            except (TypeError, ValueError):
                pmf = _gaussian_pmf(sc)
        else:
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

    retention_curve = []
    accept_curve = []
    friction_counts = []
    reject_counts = []

    if norm_personas and max_segs > 0:
        total_p = len(norm_personas)
        for si in range(max_segs):
            states = [
                (p["segments"][si]["state"] if si < len(p["segments"]) else p["segments"][-1]["state"])
                for p in norm_personas
            ]
            acc_n = sum(1 for st in states if st == "accept")
            fric_n = sum(1 for st in states if st == "friction")
            rej_n = sum(1 for st in states if st == "reject")
            kept_n = total_p - rej_n
            accept_curve.append(round(100.0 * acc_n / total_p, 1))
            retention_curve.append(round(100.0 * kept_n / total_p, 1))
            friction_counts.append(fric_n)
            reject_counts.append(rej_n)
    else:
        raw_curve = raw.get("retention_curve") or []
        retention_curve = [round(_safe_float(v, 0.0), 1) for v in raw_curve]
        raw_acc_curve = raw.get("accept_curve")
        accept_curve = [round(_safe_float(v, 0.0), 1) for v in raw_acc_curve] if isinstance(raw_acc_curve, list) else list(retention_curve)
        friction_counts = [0] * len(retention_curve)
        reject_counts = [0] * len(retention_curve)

    ssr_mean = raw.get("ssr_mean")
    if ssr_mean is None:
        ssr_mean = round(sum(p["ssr_score"] for p in norm_personas) / len(norm_personas), 2) if norm_personas else 0.0
    else:
        ssr_mean = _safe_float(ssr_mean, 0.0)

    accept_pct = raw.get("accept_pct")
    if accept_pct is None:
        accept_pct = raw.get("retention_end_pct")
    if accept_pct is None:
        acc = sum(1 for p in norm_personas if p["final_state"] == "accept")
        accept_pct = round(100.0 * acc / len(norm_personas), 1) if norm_personas else 0.0
    else:
        accept_pct = _safe_float(accept_pct, 0.0)

    hf_list = list(raw.get("hard_constraint_failures") or [])
    hl_list = list(raw.get("hallucinations") or [])
    cs_list = list(raw.get("continuity_slips") or [])
    hf_total = len(hf_list) + len(hl_list) + len(cs_list)
    default_verdict = "PASS" if (hf_total == 0 and ssr_mean >= 3.3) else "FAIL"

    cand = {
        "id": cid,
        "label": str(raw.get("label") or default_label or cid),
        "group": str(raw.get("group") or default_group),
        "verdict": str(raw.get("verdict") or default_verdict).upper(),
        "framing_check": str(raw.get("framing_check") or "aligned"),
        "hard_constraint_failures": hf_list,
        "hallucinations": hl_list,
        "continuity_slips": cs_list,
        "ssr_mean": round(ssr_mean, 2),
        "accept_pct": round(accept_pct, 1),
        "retention_curve": retention_curve,
        "accept_curve": accept_curve,
        "friction_counts": friction_counts,
        "reject_counts": reject_counts,
        "segment_labels": seg_labels,
        "segment_codes": [],
        "segment_tooltips": [],
        "personas": norm_personas,
        "top_fixes": list(raw.get("top_fixes") or []),
    }
    raw_seg_titles = raw.get("segment_titles") if isinstance(raw.get("segment_titles"), dict) else None
    _resolve_segment_metadata(cand, explicit_titles=raw_seg_titles)
    return cand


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


def _safe_resolve(base_dir: Path, relpath: str) -> Path | None:
    """Resolve relpath strictly within base_dir, rejecting traversal or external absolute paths."""
    if not relpath or not isinstance(relpath, str):
        return None
    try:
        p_in = Path(relpath)
        if p_in.is_absolute():
            return None
        base_res = base_dir.resolve()
        cand = (base_res / p_in).resolve()
        if not cand.is_relative_to(base_res):
            return None
        return cand
    except Exception:
        return None


def _detect_local_link(base_dir: Path, round_dir: Path | None, explicit_rel: str, fallbacks: tuple[str, ...]) -> str:
    base_res = base_dir.resolve()
    if explicit_rel:
        cand = _safe_resolve(base_res, explicit_rel)
        if cand and cand.is_file():
            return str(cand.relative_to(base_res))
        if round_dir:
            cand_r = _safe_resolve(round_dir, explicit_rel)
            if cand_r and cand_r.is_file() and cand_r.is_relative_to(base_res):
                return str(cand_r.relative_to(base_res))
        return ""
    if round_dir:
        for name in fallbacks:
            cand = _safe_resolve(round_dir, name)
            if cand and cand.is_file() and cand.is_relative_to(base_res):
                return str(cand.relative_to(base_res))
    return ""


def _infer_image_role(path_str: str, explicit_role: str = "") -> str:
    r = (explicit_role or "").lower().strip()
    if r in ("current", "benchmark", "evidence"):
        return r
    low = path_str.lower()
    if "benchmark" in low or "ref" in low or "标杆" in low:
        return "benchmark"
    return "current"


def _infer_image_segment_id(path_str: str, caption: str = "", explicit_seg: str = "") -> str:
    raw = str(explicit_seg or "").strip().upper()
    if raw:
        m_exp = _SEG_PREFIX_RE.match(raw)
        return m_exp.group(1).upper() if m_exp else raw
    for src in (Path(path_str).stem, caption or ""):
        m = _IMG_SEG_RE.search(src)
        if m:
            return m.group(1).upper()
    return ""


def _discover_evidence_images(base_dir: Path, round_dir: Path | None, declared: list | None) -> list[dict]:
    items: list[dict] = []
    seen: set[Path] = set()
    base_res = base_dir.resolve()

    def _add(file_path: Path | None, caption: str = "", role: str = "", segment_id: str = ""):
        if not file_path or not file_path.is_file() or file_path.suffix.lower() not in IMAGE_EXTS:
            return
        res = file_path.resolve()
        if not res.is_relative_to(base_res) or res in seen:
            return
        seen.add(res)
        rel = str(res.relative_to(base_res))
        inferred_role = _infer_image_role(rel, role)
        cap = caption.strip() if caption else res.stem.replace("_", " ")
        seg_id = _infer_image_segment_id(rel, cap, segment_id)
        items.append({
            "path": rel,
            "_abs_path": str(res),
            "caption": cap,
            "role": inferred_role,
            "segment_id": seg_id,
            "data_uri": "",
        })

    for entry in (declared or []):
        if isinstance(entry, str):
            p = _safe_resolve(base_res, entry)
            if (not p or not p.is_file()) and round_dir:
                p = _safe_resolve(round_dir, entry)
            _add(p)
        elif isinstance(entry, dict):
            raw_p = str(_pick(entry, "path", "relpath", "file", "src", default=""))
            if not raw_p:
                continue
            p = _safe_resolve(base_res, raw_p)
            if (not p or not p.is_file()) and round_dir:
                p = _safe_resolve(round_dir, raw_p)
            _add(
                p,
                str(entry.get("caption") or ""),
                str(entry.get("role") or ""),
                str(_pick(entry, "segment_id", "segment", "seg_id", default="")),
            )

    if round_dir and round_dir.is_dir():
        for sub_name in ("screenshots", "evidence"):
            sub = round_dir / sub_name
            if sub.is_dir():
                for f in sorted(sub.iterdir()):
                    if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                        _add(f)
        for f in sorted(round_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                _add(f)

    return items


def _clip_short_label(text: str, max_chars: int = 10) -> str:
    s = re.sub(r"\s+", " ", str(text or "").strip())
    if not s:
        return ""
    return s if len(s) <= max_chars else (s[: max_chars - 1] + "…")


def _normalize_dialogue(raw_dialogue: list | None) -> list[dict]:
    out: list[dict] = []
    for item in (raw_dialogue or []):
        if not isinstance(item, dict):
            continue
        txt = str(_pick(item, "text", "content", "message", default="")).strip()
        if not txt:
            continue
        raw_role = str(_pick(item, "role", "speaker", "type", default="agent")).lower().strip()
        if raw_role in ("prompt", "system", "user", "orchestrator", "dispatch"):
            norm_role = "prompt"
            default_lbl = "🎯 主控派发 / 任务指令"
        elif raw_role in ("tool", "action", "verify", "check", "exec"):
            norm_role = "tool"
            default_lbl = "🔧 关键动作 / 查证"
        else:
            norm_role = "agent"
            default_lbl = "🤖 Agent 思考与核心产出"
        out.append({
            "role": norm_role,
            "label": str(_pick(item, "label", "title", default=default_lbl)),
            "text": txt,
        })
    return out


def _normalize_production_agents(
    raw_agents: list | None,
    base_dir: Path | None = None,
    round_dir: Path | None = None,
) -> list[dict]:
    out: list[dict] = []
    for idx, item in enumerate(raw_agents or [], 1):
        if not isinstance(item, dict):
            continue
        role_txt = str(_pick(item, "role", "name", "title", default=f"Agent {idx}"))
        short_lbl = _clip_short_label(str(_pick(item, "short_label", "label", default=role_txt)), max_chars=10)
        raw_art = str(item.get("artifact_relpath") or "")
        raw_out_art = str(item.get("output_artifact") or "")
        art_rel = _detect_local_link(base_dir, round_dir, raw_art, ()) if (base_dir and raw_art) else ""
        out_art_key = _detect_local_link(base_dir, round_dir, raw_out_art, ()) if (base_dir and raw_out_art) else ""
        if not art_rel and out_art_key:
            art_rel = out_art_key
        out.append({
            "id": str(_pick(item, "id", "agent_id", default=f"A{idx}")),
            "role": role_txt,
            "short_label": short_lbl,
            "model": str(_pick(item, "model", default="")),
            "stage": str(_pick(item, "stage", "step", "phase", default=f"第 {idx} 棒")),
            "summary": str(_pick(item, "summary", "desc", "description", "work", default="")),
            "output_artifact": raw_out_art,
            "output_artifact_key": out_art_key or art_rel,
            "artifact_relpath": art_rel,
            "dialogue": _normalize_dialogue(item.get("dialogue")),
        })
    return out


def _normalize_exploration(raw_exp: dict | None, base_dir: Path | None = None) -> dict | None:
    if not isinstance(raw_exp, dict):
        return None
    exp = dict(raw_exp)
    raw_scouts = [s for s in (exp.get("scouts") or []) if isinstance(s, dict)]
    norm_scouts: list[dict] = []
    for idx, sc in enumerate(raw_scouts, 1):
        role_txt = str(_pick(sc, "role", "name", default=f"探索侦察员 {idx}"))
        short_lbl = _clip_short_label(str(_pick(sc, "short_label", "label", default=role_txt)), max_chars=10)
        raw_art = str(_pick(sc, "artifact_relpath", "output_artifact", default=""))
        art_rel = _detect_local_link(base_dir, None, raw_art, ()) if (base_dir and raw_art) else ""
        norm_scouts.append({
            "id": str(_pick(sc, "id", default=f"S{idx}")),
            "role": role_txt,
            "short_label": short_lbl,
            "track": str(sc.get("track") or ""),
            "model": str(sc.get("model") or ""),
            "findings": [str(f) for f in (sc.get("findings") or []) if str(f or "").strip()],
            "output_artifact": str(sc.get("output_artifact") or ""),
            "artifact_relpath": art_rel,
            "dialogue": _normalize_dialogue(sc.get("dialogue")),
        })
    exp["scouts"] = norm_scouts
    return exp


def load_round_detail(
    round_dir: Path,
    fallback_name: str = "",
    base_dir: Path | None = None,
    ledger_evidence: list | None = None,
    ledger_segment_titles: dict | None = None,
    ledger_single_change: str = "",
    ledger_hypothesis: str = "",
    ledger_artifact_relpath: str = "",
    ledger_production_agents: list | None = None,
) -> dict:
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
                p0.append(f"[前后矛盾 / 流程缺口] {cs}")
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
            "P0": p0 or ["本轮无硬约束 / 事实编造 / 前后矛盾触发。"],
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
    artifact_rel = _detect_local_link(
        root,
        round_dir,
        str(meta.get("artifact_relpath") or ledger_artifact_relpath or ""),
        ("artifact.html", "artifact.md", "proposal.md", "report.md", "output.md"),
    )
    samples_rel = _detect_local_link(root, round_dir, str(meta.get("samples_relpath") or ""), ("samples.html",))

    # Resolve human-readable segment titles (explicit > Markdown ## headings > single_change/hypothesis fallback)
    merged_explicit_titles: dict[str, str] = {}
    for src_map in (
        ledger_segment_titles if isinstance(ledger_segment_titles, dict) else None,
        meta.get("segment_titles") if isinstance(meta.get("segment_titles"), dict) else None,
        review_single.get("segment_titles") if isinstance(review_single, dict) and isinstance(review_single.get("segment_titles"), dict) else None,
    ):
        if src_map:
            for k, v in src_map.items():
                if str(v or "").strip():
                    merged_explicit_titles[str(k).upper().strip()] = str(v).strip()

    md_titles = _extract_md_segment_titles(root, artifact_rel)
    text_titles = _extract_text_segment_titles(
        str(meta.get("single_change") or ""),
        str(meta.get("hypothesis") or ""),
        ledger_single_change,
        ledger_hypothesis,
    )
    for c in candidates:
        _resolve_segment_metadata(
            c,
            explicit_titles=merged_explicit_titles,
            md_titles=md_titles,
            text_titles=text_titles,
        )

    declared_imgs = list(meta.get("evidence_images") or []) + list(ledger_evidence or [])
    evidence_images = _discover_evidence_images(root, round_dir, declared_imgs)
    raw_prod_agents = (
        meta.get("production_agents")
        if isinstance(meta.get("production_agents"), list) and meta.get("production_agents")
        else (ledger_production_agents if isinstance(ledger_production_agents, list) else [])
    )
    production_agents = _normalize_production_agents(raw_prod_agents, base_dir=root, round_dir=round_dir)

    return {
        "round": rname,
        "meta": meta,
        "candidates": candidates,
        "arena": arena,
        "takeaways": takeaways,
        "artifact_relpath": artifact_rel,
        "samples_relpath": samples_rel,
        "evidence_images": evidence_images,
        "production_agents": production_agents,
    }


def find_round_dir(base_dir: Path, rname: str, rel_hint: str = "") -> Path | None:
    if rel_hint:
        p = _safe_resolve(base_dir, rel_hint)
        if p:
            if p.is_file():
                p = p.parent
            if p.is_dir():
                return p
    for rel_cand in (
        f"rounds/{rname}",
        f"rounds/{rname.lower()}",
        rname,
        rname.lower(),
    ):
        cand = _safe_resolve(base_dir, rel_cand)
        if cand and cand.is_dir():
            return cand
    rounds_root = _safe_resolve(base_dir, "rounds")
    if rounds_root and rounds_root.is_dir():
        target_low = rname.lower().strip()
        for sub in sorted(rounds_root.iterdir()):
            if sub.is_dir() and sub.name.lower().strip() == target_low:
                safe_sub = _safe_resolve(base_dir, f"rounds/{sub.name}")
                if safe_sub and safe_sub.is_dir():
                    return safe_sub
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

        tp = _safe_int(cm.get("tp"), 0)
        fp = _safe_int(cm.get("fp"), 0)
        tn = _safe_int(cm.get("tn"), 0)
        fn = _safe_int(cm.get("fn"), 0)
        prec = _safe_float(cm.get("precision"), 0.0)
        rec = _safe_float(cm.get("recall"), 0.0)
        f1 = _safe_float(cm.get("f1"), 0.0)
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
                    dossier_issues.append(f"tp_vs_fp_pairs[{i-1}] 是纯字符串而非结构化对象")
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
                    dossier_issues.append(f"tp_vs_fn_pairs[{i-1}] 是纯字符串而非结构化对象")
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
                    dossier_issues.append(f"equifinality_cases[{i-1}] 是纯字符串而非结构化对象")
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


def _collect_blockers_from_cand(c0: dict) -> list[dict]:
    out = []
    for x in (c0.get("hard_constraint_failures") or []):
        out.append({"category": "硬约束失败", "text": str(x)})
    for x in (c0.get("hallucinations") or []):
        out.append({"category": "事实编造", "text": str(x)})
    for x in (c0.get("continuity_slips") or []):
        out.append({"category": "前后矛盾 / 流程缺口", "text": str(x)})
    return out


def _embed_assets(ws: dict, target_dir: Path, max_embed_kb: int = 400) -> None:
    """Budgeted embedding for text artifacts (Markdown/JSON/HTML) & small evidence screenshots."""
    max_text_bytes = max(32, int(max_embed_kb)) * 1024
    per_file_cap = 45 * 1024
    fallback_cap = 32 * 1024
    used_text_bytes = 0
    used_fallback_bytes = 0
    embedded: dict[str, dict] = {}
    target_res = target_dir.resolve()

    def _try_embed_text(key: str, relpath: str, title: str):
        nonlocal used_text_bytes, used_fallback_bytes
        if not relpath or key in embedded:
            return
        p = _safe_resolve(target_res, relpath)
        if not p or not p.is_file():
            return
        try:
            raw_bytes = p.read_bytes()
        except Exception:
            return
        total_b = len(raw_bytes)
        ext = p.suffix.lower().lstrip(".") or "txt"
        remaining = max_text_bytes - used_text_bytes
        if remaining <= 2048:
            # Store bounded UTF-8-clean head preview so drawer still opens gracefully
            fb_allow = min(2048, fallback_cap - used_fallback_bytes)
            if fb_allow <= 0:
                return
            head = _utf8_slice_bytes(raw_bytes, fb_allow)
            head_b = len(head.encode("utf-8"))
            used_fallback_bytes += head_b
            used_text_bytes += head_b
            embedded[key] = {
                "key": key,
                "title": title,
                "relpath": relpath,
                "ext": ext,
                "content": head,
                "truncated": total_b > head_b,
                "total_bytes": total_b,
            }
            return
        allow = min(per_file_cap, remaining)
        text = _utf8_slice_bytes(raw_bytes, allow)
        text_b = len(text.encode("utf-8"))
        truncated = total_b > text_b
        used_text_bytes += text_b
        embedded[key] = {
            "key": key,
            "title": title,
            "relpath": relpath,
            "ext": ext,
            "content": text,
            "truncated": truncated,
            "total_bytes": total_b,
        }

    # Priority 1: Pre-V0 briefs
    for fname, title in (("exploration_brief.md", "开工简报 (exploration_brief.md)"), ("program.md", "实验宪法 (program.md)")):
        if (target_dir / fname).is_file():
            _try_embed_text(fname, fname, title)

    # Priority 2: best_checkpoint artifact
    best = ws.get("best_checkpoint") or ""
    rounds = ws.get("rounds") or []
    details = ws.get("details") or {}

    def _art_for(rname: str) -> str:
        r_obj = next((r for r in rounds if r["round"] == rname), None)
        if r_obj and r_obj.get("artifact_relpath"):
            return r_obj["artifact_relpath"]
        d_obj = details.get(rname)
        if d_obj and d_obj.get("artifact_relpath"):
            return d_obj["artifact_relpath"]
        return ""

    if best:
        art = _art_for(best)
        if art:
            _try_embed_text(art, art, f"{best} 产物 ({Path(art).name})")

    # Priority 3: latest 3 rounds
    for r in reversed(rounds[-3:]):
        if r.get("artifact_relpath"):
            _try_embed_text(r["artifact_relpath"], r["artifact_relpath"], f"{r['round']} 产物 ({Path(r['artifact_relpath']).name})")

    # Priority 4: remaining rounds & single-round details
    for r in reversed(rounds):
        if r.get("artifact_relpath"):
            _try_embed_text(r["artifact_relpath"], r["artifact_relpath"], f"{r['round']} 产物 ({Path(r['artifact_relpath']).name})")
    for rname, d in details.items():
        if d.get("artifact_relpath"):
            _try_embed_text(d["artifact_relpath"], d["artifact_relpath"], f"{rname} 产物 ({Path(d['artifact_relpath']).name})")
        for ag in (d.get("production_agents") or []):
            for ag_art in (ag.get("artifact_relpath") or "", ag.get("output_artifact_key") or ""):
                if ag_art:
                    _try_embed_text(ag_art, ag_art, f"{rname} · {ag.get('role') or ag.get('id')} ({Path(ag_art).name})")
    exp_obj = ws.get("exploration")
    if isinstance(exp_obj, dict):
        for sc in (exp_obj.get("scouts") or []):
            sc_art = sc.get("artifact_relpath") or ""
            if sc_art:
                _try_embed_text(sc_art, sc_art, f"探索 · {sc.get('role') or sc.get('id')} ({Path(sc_art).name})")

    ws["embedded_files"] = embedded

    # Embed evidence screenshots as base64 data URIs (budgeted up to 3.0MB; sips JPEG transcode for >100KB PNGs)
    img_budget = 3000 * 1024
    per_img_cap = 600 * 1024
    img_used = 0
    sips_bin = shutil.which("sips")
    order_rnames = []
    if best and best in details:
        order_rnames.append(best)
    for rname in reversed(list(details.keys())):
        if rname not in order_rnames:
            order_rnames.append(rname)

    for rname in order_rnames:
        for img in (details[rname].get("evidence_images") or []):
            raw_abs = img.pop("_abs_path", "")
            abs_p = Path(raw_abs).resolve() if raw_abs else None
            if not abs_p or not abs_p.is_file() or not abs_p.is_relative_to(target_res):
                continue
            try:
                raw = abs_p.read_bytes()
            except Exception:
                continue
            embed_bytes = raw
            mime, _ = mimetypes.guess_type(str(abs_p))
            embed_mime = mime or "image/png"
            if len(raw) > 100 * 1024 and sips_bin:
                tmp_jpg = None
                try:
                    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
                        tmp_jpg = Path(tf.name)
                    res = subprocess.run(
                        [sips_bin, "-s", "format", "jpeg", "-s", "formatOptions", "72", "-Z", "960", str(abs_p), "--out", str(tmp_jpg)],
                        capture_output=True,
                        timeout=15,
                    )
                    if res.returncode == 0 and tmp_jpg.is_file():
                        jpg_bytes = tmp_jpg.read_bytes()
                        if 0 < len(jpg_bytes) < len(raw):
                            embed_bytes = jpg_bytes
                            embed_mime = "image/jpeg"
                except Exception:
                    pass
                finally:
                    if tmp_jpg:
                        tmp_jpg.unlink(missing_ok=True)
            if len(embed_bytes) <= per_img_cap and (img_used + len(embed_bytes)) <= img_budget:
                img["data_uri"] = f"data:{embed_mime};base64,{base64.b64encode(embed_bytes).decode('ascii')}"
                img_used += len(embed_bytes)


def load_workspace(target_dir: Path, max_embed_kb: int = 400) -> dict:
    """Load either an experiment dir (ledger.json + rounds) or a single round dir."""
    ledger = load_json(target_dir / "ledger.json", None)
    symposiums = load_symposiums(target_dir)
    rounds_summary = []
    round_details = {}
    matched_round_dirs: set[Path] = set()
    root_samples = "samples.html" if (target_dir / "samples.html").is_file() else ""
    brief_rel = "exploration_brief.md" if (target_dir / "exploration_brief.md").is_file() else ""
    program_rel = "program.md" if (target_dir / "program.md").is_file() else ""

    persona_catalog: dict[str, str] = {}
    data_conflicts: list[dict] = []

    if isinstance(ledger, dict) and isinstance(ledger.get("rounds"), list):
        raw_exploration = ledger.get("exploration") or load_json(target_dir / "exploration.json", None)
        exploration = _normalize_exploration(raw_exploration, base_dir=target_dir)
        pre_v0_personas = list(ledger.get("pre_v0_personas") or [])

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
            merged_ledger_seg_titles: dict[str, str] = {}
            if isinstance(ledger.get("segment_titles"), dict):
                merged_ledger_seg_titles.update(ledger["segment_titles"])
            if isinstance(r.get("segment_titles"), dict):
                merged_ledger_seg_titles.update(r["segment_titles"])
            detail = load_round_detail(
                rdir,
                fallback_name=rname,
                base_dir=target_dir,
                ledger_evidence=r.get("evidence_images"),
                ledger_segment_titles=merged_ledger_seg_titles or None,
                ledger_single_change=str(r.get("single_change") or ""),
                ledger_hypothesis=str(r.get("hypothesis") or ""),
                ledger_artifact_relpath=str(r.get("artifact_relpath") or ""),
                ledger_production_agents=r.get("production_agents"),
            ) if rdir else None

            raw_ledger_gate = str(_pick(r, "gate_verdict", "absolute_verdict", default="")).upper()
            if m.get("hard_gate_pass") is False:
                raw_ledger_gate = "FAIL"
            raw_ledger_hf = _pick(m, "hard_defect_count", "hard_defects")
            if raw_ledger_hf is None:
                raw_ledger_hf = _pick(r, "hard_defect_count", "hard_defects")

            gate_verdict = raw_ledger_gate
            hard_defects = raw_ledger_hf
            persona_scores = {}
            persona_scores_by_id = {}
            review_blockers: list[dict] = []
            round_conflict = None

            if detail and detail["candidates"]:
                round_details[rname] = detail
                c0 = detail["candidates"][0]
                if ssr_core is None:
                    ssr_core = c0["ssr_mean"]
                if ssr_all is None:
                    ssr_all = c0["ssr_mean"]
                if acc is None:
                    acc = c0["accept_pct"]

                review_blockers = _collect_blockers_from_cand(c0)
                review_hf = len(review_blockers)
                review_gate = str(c0.get("verdict") or "").upper()
                l_hf_opt = _safe_int(raw_ledger_hf, 0) if raw_ledger_hf is not None else None
                strict_gate, strict_hf = _strict_reconcile_gate(
                    raw_ledger_gate,
                    l_hf_opt,
                    review_gate,
                    review_hf,
                )

                # Detect conflict between ledger.json and review.json (strict-first reconciliation)
                hf_mismatch = (l_hf_opt is not None and l_hf_opt != review_hf)
                gate_mismatch = (bool(raw_ledger_gate) and bool(review_gate) and raw_ledger_gate != review_gate)
                if hf_mismatch or gate_mismatch:
                    cat_counts: dict[str, int] = {}
                    for b in review_blockers:
                        cat_counts[b["category"]] = cat_counts.get(b["category"], 0) + 1
                    cat_desc = "、".join(f"{v} 条{k}" for k, v in cat_counts.items())
                    review_desc = f"{review_hf} 项" + (f"（{cat_desc}）" if cat_desc else "")
                    gate_cn = {"PASS": "达标", "FAIL": "待修", "REVIEW": "待复核", "": "未记"}
                    l_hf_int = l_hf_opt if l_hf_opt is not None else 0
                    l_hf_label = f"{l_hf_opt} 项" if l_hf_opt is not None else "未记项"
                    l_gate_label = gate_cn.get(raw_ledger_gate, raw_ledger_gate or "未记")
                    r_gate_label = gate_cn.get(review_gate, review_gate or "未记")
                    if review_hf > l_hf_int or (review_gate == "FAIL" and raw_ledger_gate != "FAIL"):
                        stricter_side = "review"
                        summary = (
                            f"{rname} 账本记 {l_hf_label}/{l_gate_label}，"
                            f"盲审原始报告含 {review_desc}/{r_gate_label}，已按更严格口径展示"
                        )
                    else:
                        stricter_side = "ledger"
                        summary = (
                            f"{rname} 账本硬检记 {l_hf_label}/{l_gate_label}，"
                            f"盲审报告为 {review_desc}/{r_gate_label}，已按更严格口径展示"
                        )
                    round_conflict = {
                        "round": rname,
                        "ledger_hf": l_hf_opt,
                        "ledger_gate": raw_ledger_gate,
                        "review_hf": review_hf,
                        "review_gate": review_gate,
                        "strict_hf": strict_hf,
                        "strict_gate": strict_gate,
                        "stricter_side": stricter_side,
                        "summary": summary,
                    }
                    data_conflicts.append(round_conflict)

                gate_verdict = strict_gate
                hard_defects = strict_hf
                for p in c0.get("personas") or []:
                    pid = p["id"]
                    persona_catalog[pid] = p["name"]
                    persona_scores[p["name"]] = p["ssr_score"]
                    persona_scores_by_id[pid] = p["ssr_score"]

            if not gate_verdict:
                gate_verdict = "PASS" if (m.get("hard_gate_pass") is not False and _safe_float(ssr_core, 0.0) >= 3.3 and _safe_int(hard_defects, 0) == 0) else "FAIL"

            # Verify artifact & samples paths actually exist
            art_raw = str(r.get("artifact_relpath") or "")
            art_rel = _detect_local_link(target_dir, rdir, art_raw, ()) or (detail["artifact_relpath"] if detail else "")
            smp_raw = str(r.get("samples_relpath") or "")
            smp_rel = _detect_local_link(target_dir, rdir, smp_raw, ()) or (detail["samples_relpath"] if detail else "") or root_samples

            rounds_summary.append({
                "round": rname,
                "base_checkpoint": str(r.get("base_checkpoint") or "-"),
                "design_summary": str(r.get("design_summary") or ""),
                "change_plain": str(r.get("change_plain") or ""),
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
                "hard_defect_count": _safe_int(hard_defects, 0),
                "rolled_back_to": str(r.get("rolled_back_to") or ""),
                "reflection": str(r.get("reflection") or ""),
                "ssr_core": round(_safe_float(ssr_core, 0.0), 2),
                "ssr_all": round(_safe_float(ssr_all, 0.0), 2),
                "accept_pct": round(_safe_float(acc, 0.0), 1),
                "persona_count": m.get("persona_count") or len(persona_scores_by_id) or None,
                "sample_count": m.get("sample_count"),
                "blind_vs_best": str(m.get("blind_vs_best") or ""),
                "blind_vs_benchmark": str(m.get("blind_vs_benchmark") or m.get("blind_vs_human_benchmark") or ""),
                "artifact_relpath": art_rel,
                "samples_relpath": smp_rel,
                "persona_scores": persona_scores,
                "persona_scores_by_id": persona_scores_by_id,
                "review_blockers": review_blockers,
                "data_conflict": round_conflict,
                "has_detail": rname in round_details,
            })

        raw_best = str(ledger.get("best_checkpoint") or (rounds_summary[-1]["round"] if rounds_summary else "V0"))
        by_low = {r["round"].lower(): r["round"] for r in rounds_summary}
        norm_best = by_low.get(raw_best.lower(), raw_best)

        phase = str(ledger.get("phase") or ("exploring" if not rounds_summary else "iterating")).lower()

        ws = {
            "mode": "experiment",
            "is_pre_v0": len(rounds_summary) == 0,
            "phase": phase,
            "has_evolution": len(rounds_summary) > 0,
            "project": str(ledger.get("project") or target_dir.name),
            "primary_target": str(ledger.get("primary_target") or "核心产物质量"),
            "out_of_scope": str(ledger.get("out_of_scope") or "无特殊排除项"),
            "iteration_mode": str(ledger.get("iteration_mode") or "prompt"),
            "max_rounds": max(1, _safe_int(ledger.get("max_rounds"), 50)),
            "stop_criteria": str(ledger.get("stop_criteria") or ""),
            "best_checkpoint": norm_best,
            "root_samples": root_samples,
            "brief_relpath": brief_rel,
            "program_relpath": program_rel,
            "exploration": exploration,
            "pre_v0_personas": pre_v0_personas,
            "persona_catalog": persona_catalog,
            "data_conflicts": data_conflicts,
            "rounds": rounds_summary,
            "details": round_details,
            "symposiums": symposiums,
            "_matched_round_dirs": [str(p) for p in matched_round_dirs],
        }
        _embed_assets(ws, target_dir, max_embed_kb=max_embed_kb)
        return ws

    # Single-round directory mode
    detail = load_round_detail(target_dir, base_dir=target_dir)
    rname = detail["round"]
    meta = detail["meta"]
    round_details[rname] = detail
    if detail["candidates"]:
        for p in detail["candidates"][0].get("personas") or []:
            persona_catalog[p["id"]] = p["name"]

    ws = {
        "mode": "single_round",
        "is_pre_v0": False,
        "phase": "iterating",
        "has_evolution": False,
        "project": str(meta.get("title") or f"Iter Craft · {rname}"),
        "primary_target": str(meta.get("primary_target") or "核心产物质量（单轮独立评审视图）"),
        "out_of_scope": str(meta.get("out_of_scope") or "无特殊排除项"),
        "iteration_mode": str(meta.get("iteration_mode") or "prompt"),
        "max_rounds": max(1, _safe_int(meta.get("max_rounds"), 50)),
        "stop_criteria": str(meta.get("stop_criteria") or ""),
        "best_checkpoint": rname,
        "root_samples": root_samples,
        "brief_relpath": brief_rel,
        "program_relpath": program_rel,
        "exploration": None,
        "pre_v0_personas": [],
        "persona_catalog": persona_catalog,
        "data_conflicts": [],
        "rounds": [],
        "details": round_details,
        "symposiums": symposiums,
    }
    _embed_assets(ws, target_dir, max_embed_kb=max_embed_kb)
    return ws


def validate_workspace_integrity(ws: dict, target_dir: Path, allow_incomplete: bool = False) -> None:
    """Fail-fast gate against silent schema drift (allows valid Pre-V0 empty rounds)."""
    errors: list[str] = []
    warnings: list[str] = []

    rounds = ws.get("rounds") or []
    round_names = {r["round"] for r in rounds}
    round_names_low = {r["round"].lower() for r in rounds}
    if rounds and ws.get("best_checkpoint") and ws["best_checkpoint"] not in round_names:
        errors.append(
            f"ledger.json 的 best_checkpoint='{ws['best_checkpoint']}' 在 rounds {sorted(round_names)} 中不存在，请修正。"
        )
    matched_dirs = {Path(p).resolve() for p in (ws.get("_matched_round_dirs") or [])}

    rounds_root = target_dir / "rounds"
    unmatched_dirs: list[str] = []
    if rounds_root.is_dir() and rounds:
        for sub in sorted(rounds_root.iterdir()):
            if sub.is_dir() and sub.resolve() not in matched_dirs:
                unmatched_dirs.append(sub.name)
    if unmatched_dirs:
        warnings.append(f"rounds/ 下存在未被 ledger.json 匹配的目录: {', '.join(unmatched_dirs)}")

    for r in rounds:
        if _safe_float(r.get("ssr_core"), 0.0) == 0.0 and _safe_float(r.get("accept_pct"), 0.0) == 0.0 and not r.get("has_detail"):
            hint = f"（检测到未匹配目录: {', '.join(unmatched_dirs)}）" if unmatched_dirs else ""
            errors.append(
                f"轮次 '{r['round']}' 核心指标全为 0（ssr_core=0.0, accept_pct=0.0）且未匹配到 review.json{hint}。"
            )

    for sp in (ws.get("symposiums") or []):
        sid = sp.get("id") or "S?"
        src = sp.get("source_file") or "symposium.json"
        trig = sp.get("triggered_after_round") or ""
        if rounds and trig and trig.lower() not in round_names_low:
            errors.append(
                f"研讨会 {sid} ({src}) 的 triggered_after_round='{trig}' 在 ledger.json 轮次 {sorted(round_names)} 中不存在。"
            )
        stages = sp.get("dialogue_rounds") or []
        non_empty_quotes = sum(1 for st in stages for c in (st.get("cards") or []) if (c.get("summary") or "").strip())
        if non_empty_quotes == 0:
            errors.append(f"研讨会 {sid} ({src}) 未解析到任何有效专家发言。")
        genes = sp.get("gene_hypotheses") or []
        valid_genes = sum(1 for g in genes if (g.get("name") or "").strip() and ((g.get("plain_rule") or g.get("formula") or "").strip()))
        if valid_genes == 0:
            errors.append(f"研讨会 {sid} ({src}) 未解析到任何有效基因条目。")
        cm = sp.get("confusion_summary") or {}
        if (_safe_int(cm.get("tp"), 0) + _safe_int(cm.get("fp"), 0) + _safe_int(cm.get("tn"), 0) + _safe_int(cm.get("fn"), 0)) == 0:
            errors.append(f"研讨会 {sid} ({src}) 的 confusion_summary 全为 0。")
        for di in (sp.get("_dossier_issues") or []):
            errors.append(f"研讨会 {sid} ({src}) 案卷格式错误：{di}")
        dos = sp.get("dossier") or {}
        if not (dos.get("tp_vs_fp_pairs") or dos.get("tp_vs_fn_pairs") or dos.get("equifinality_cases")):
            errors.append(f"研讨会 {sid} ({src}) 的 dossier 案卷为空。")

    for w in warnings:
        print(f"[WARN] {w}", file=sys.stderr)
    if errors:
        msg = "Dashboard integrity check FAILED:\n  - " + "\n  - ".join(errors)
        if allow_incomplete:
            print(f"[WARN] {msg}", file=sys.stderr)
        else:
            raise RuntimeError(msg)


_VOID_HTML_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr",
})


def _extract_static_inner_html(body_html: str, target_ids: set[str]) -> dict[str, str]:
    """Extract static inner HTML for server-rendered elements in target_ids."""
    if not target_ids:
        return {}
    out: dict[str, str] = {}
    active: list[tuple[str, int, list[str]]] = []

    class _P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            t = tag.lower()
            attr_dict = dict(attrs)
            el_id = attr_dict.get("id")
            raw = self.get_starttag_text() or f"<{tag}>"
            for idx in range(len(active)):
                rid, depth, buf = active[idx]
                buf.append(raw)
                if t not in _VOID_HTML_TAGS:
                    active[idx] = (rid, depth + 1, buf)
            if el_id in target_ids and el_id not in out and t not in _VOID_HTML_TAGS:
                active.append((el_id, 1, []))

        def handle_startendtag(self, tag, attrs):
            raw = self.get_starttag_text() or f"<{tag}/>"
            for _, _, buf in active:
                buf.append(raw)

        def handle_endtag(self, tag):
            t = tag.lower()
            if t in _VOID_HTML_TAGS:
                return
            raw = f"</{tag}>"
            still_active = []
            for rid, depth, buf in active:
                depth -= 1
                if depth <= 0:
                    out[rid] = "".join(buf)
                else:
                    buf.append(raw)
                    still_active.append((rid, depth, buf))
            active[:] = still_active

        def handle_data(self, data):
            for _, _, buf in active:
                buf.append(data)

        def handle_entityref(self, name):
            for _, _, buf in active:
                buf.append(f"&{name};")

        def handle_charref(self, name):
            for _, _, buf in active:
                buf.append(f"&#{name};")

    _P(convert_charrefs=False).feed(body_html)
    return out


def verify_rendered_html(html_text: str, required_ids: list[str], expect_personas: bool, has_symposiums: bool = False) -> None:
    if not shutil.which("node"):
        print("[WARN] node not found in PATH; skipping DOM self-check.", file=sys.stderr)
        return
    start = html_text.find("<script>")
    end = html_text.rfind("</script>")
    if start == -1 or end == -1:
        raise RuntimeError("No <script> block found in dashboard HTML")
    js_code = html_text[start + len("<script>"):end]

    # Only register IDs that ACTUALLY exist in the rendered HTML (no auto-vivification!)
    body_html = html_text[:start]
    existing_ids = sorted(set(re.findall(r'\bid="([^"]+)"', body_html)))
    static_inner = _extract_static_inner_html(body_html, set(required_ids))
    existing_json = json.dumps(existing_ids)
    static_inner_json = json.dumps(static_inner, ensure_ascii=False)
    req_json = json.dumps(required_ids)
    exp_p = "true" if expect_personas else "false"
    has_symp = "true" if has_symposiums else "false"

    harness = f"""
const existingIds = new Set({existing_json});
const elements = {{}};
function makeEl(id) {{
  return {{
    id, _innerHTML: '', value: '', dataset: {{}}, style: {{}},
    className: '',
    _classes: new Set(),
    classList: {{
      add(...cs) {{ cs.forEach(c => this._p._classes.add(c)); }},
      remove(...cs) {{ cs.forEach(c => this._p._classes.delete(c)); }},
      toggle(c, f) {{ if (f === undefined) {{ if (this._p._classes.has(c)) this._p._classes.delete(c); else this._p._classes.add(c); }} else if (f) this._p._classes.add(c); else this._p._classes.delete(c); }},
      contains(c) {{ return this._p._classes.has(c); }},
    }},
    set innerHTML(v) {{ this._innerHTML = String(v); }},
    get innerHTML() {{ return this._innerHTML; }},
    set textContent(v) {{ this._innerHTML = String(v); }},
    get textContent() {{ return this._innerHTML; }},
    querySelectorAll() {{ return []; }},
    querySelector() {{ return null; }},
    setAttribute() {{}},
    addEventListener() {{}},
    scrollIntoView() {{}},
    getBoundingClientRect() {{ return {{ left: 0, width: 960, top: 0, height: 260 }}; }},
  }};
}}
const staticInner = {static_inner_json};
for (const id of existingIds) {{
  const el = makeEl(id);
  el.classList._p = el;
  if (staticInner[id]) el._innerHTML = staticInner[id];
  elements[id] = el;
}}
const docListeners = {{}};
global.document = {{
  getElementById(id) {{ return elements[id] || null; }},
  querySelectorAll() {{ return []; }},
  querySelector() {{ return null; }},
  addEventListener(type, fn) {{
    if (!docListeners[type]) docListeners[type] = [];
    docListeners[type].push(fn);
  }},
}};
global.window = {{ addEventListener() {{}}, innerWidth: 1440 }};

{js_code}

const required = {req_json};
const missingDom = required.filter(id => !existingIds.has(id));
if (missingDom.length) {{
  console.error('MISSING_DOM_IDS:', missingDom.join(','));
  process.exit(1);
}}
const empty = required.filter(id => !(elements[id] && elements[id].innerHTML && elements[id].innerHTML.trim().length > 5));
if (empty.length) {{
  console.error('EMPTY_SECTIONS:', empty.join(','));
  process.exit(2);
}}

// Check for leaked undefined/NaN ONLY outside user prose / raw artifact code blocks
function stripProse(html) {{
  let s = String(html || '');
  s = s.replace(/<pre[\\s\\S]*?<\\/pre>/gi, ' ');
  s = s.replace(/<code[\\s\\S]*?<\\/code>/gi, ' ');
  s = s.replace(/<([a-z0-9]+)[^>]*data-prose="1"[^>]*>[\\s\\S]*?<\\/\\1>/gi, ' ');
  return s.replace(/<[^>]+>/g, ' ');
}}

const badLeaks = [];
for (const [id, el] of Object.entries(elements)) {{
  if (id === 'stage-inspector') continue;
  const text = stripProse(el.innerHTML || '');
  if (/\\bundefined\\b|\\bNaN\\b/.test(text)) {{
    badLeaks.push(id);
  }}
}}
if (badLeaks.length) {{
  console.error('UNDEFINED_OR_NAN_LEAK:', badLeaks.join(','));
  process.exit(3);
}}

if ({exp_p}) {{
  const pm = (elements['persona-matrix'] && elements['persona-matrix'].innerHTML) || '';
  if (pm.includes('暂无盲审角色数据') || pm.trim().length < 40) {{
    console.error('PLACEHOLDER_PERSONA_RENDER: persona-matrix');
    process.exit(4);
  }}
}}

// Interactive test 1: switch rounds if > 1 detail
const dKeys = Object.keys(WS.details || {{}});
if (dKeys.length > 1) {{
  selectRound(dKeys[0]);
  selectRound(dKeys[dKeys.length - 1]);
  if (ACTIVE_ROUND !== dKeys[dKeys.length - 1]) {{
    console.error('ROUND_SWITCH_FAILED');
    process.exit(6);
  }}
}}

// Interactive test 2: apply ledger filter + sort + search if evolution exists
if (WS.has_evolution && elements['ledger-tbl']) {{
  setLedgerFilter('key');
  setLedgerFilter('all');
  toggleLedgerSort();
  toggleLedgerSort();
  onLedgerSearch(WS.best_checkpoint || 'V0');
  if (!elements['ledger-tbl'].innerHTML || elements['ledger-tbl'].innerHTML.length < 20) {{
    console.error('LEDGER_SEARCH_BROKEN');
    process.exit(7);
  }}
  onLedgerSearch('');
  if (!elements['ledger-tbl'].innerHTML || elements['ledger-tbl'].innerHTML.length < 20) {{
    console.error('LEDGER_FILTER_BROKEN');
    process.exit(7);
  }}
}}

// Interactive test 3: unified master topology renders cleanly & updates on round switch
if (elements['master-topo-svg']) {{
  const initialSvg = elements['master-topo-svg'].innerHTML || '';
  if (initialSvg.trim().length < 50 || !initialSvg.includes('<g')) {{
    console.error('MASTER_TOPO_EMPTY');
    process.exit(9);
  }}
  if (dKeys.length > 1) {{
    selectRound(dKeys[0]);
    const svgA = elements['master-topo-svg'].innerHTML || '';
    selectRound(dKeys[dKeys.length - 1]);
    const svgB = elements['master-topo-svg'].innerHTML || '';
    if (svgA === svgB || !svgB.includes(dKeys[dKeys.length - 1])) {{
      console.error('MASTER_TOPO_SWITCH_BROKEN');
      process.exit(9);
    }}
  }}
}}

// Interactive test 4: Inline #topo-stage inspector (Scout / Prod / Reviewer / Artifact + return to overview)
const clickFns = docListeners['click'] || [];
const embKeys = Object.keys(WS.embedded_files || {{}});
if (elements['stage-inspector']) {{
  const scoutsList = (WS.exploration && WS.exploration.scouts) || [];
  if (scoutsList.length > 0) {{
    openStageNode('scout', 0);
    if (STAGE_MODE !== 'node' || !elements['stage-inspector'].innerHTML || elements['stage-inspector'].innerHTML.trim().length < 20) {{
      console.error('STAGE_SCOUT_BROKEN');
      process.exit(15);
    }}
    returnToStageOverview();
    if (STAGE_MODE !== 'overview') {{
      console.error('STAGE_RETURN_OVERVIEW_BROKEN');
      process.exit(15);
    }}
  }}
  if (ACTIVE_ROUND && WS.details && WS.details[ACTIVE_ROUND]) {{
    const curD = WS.details[ACTIVE_ROUND];
    const pAgents = curD.production_agents || [];
    if (pAgents.length > 0) {{
      openStageNode('prod', 0);
      if (STAGE_MODE !== 'node' || !elements['stage-inspector'].innerHTML || elements['stage-inspector'].innerHTML.trim().length < 20) {{
        console.error('STAGE_PROD_BROKEN');
        process.exit(16);
      }}
      returnToStageOverview();
    }}
    const curC0 = (curD.candidates && curD.candidates[0]) || null;
    if (curC0 && (curC0.personas || []).length > 0 && clickFns.length > 0) {{
      const mockRevNode = {{
        dataset: {{ action: 'inspect-node', agentScope: 'reviewer', idx: '0' }},
        closest(sel) {{
          if (sel === '[data-action]') return this;
          return null;
        }},
      }};
      clickFns.forEach(fn => fn({{ target: mockRevNode, stopPropagation() {{}}, preventDefault() {{}} }}));
      if (STAGE_MODE !== 'node' || !elements['stage-inspector'].innerHTML || elements['stage-inspector'].innerHTML.trim().length < 20) {{
        console.error('STAGE_REVIEWER_BROKEN');
        process.exit(17);
      }}
      returnToStageOverview();
    }}
  }}
  if (embKeys.length > 0 && clickFns.length > 0) {{
    const mockArtBtn = {{
      dataset: {{ action: 'inspect-artifact', key: embKeys[0] }},
      closest(sel) {{
        if (sel === '[data-action]' || sel === '[data-stop="1"]') return this;
        return null;
      }},
    }};
    clickFns.forEach(fn => fn({{ target: mockArtBtn, stopPropagation() {{}}, preventDefault() {{}} }}));
    if (STAGE_MODE !== 'artifact' || !elements['stage-inspector'].innerHTML || elements['stage-inspector'].innerHTML.trim().length < 10) {{
      console.error('STAGE_ARTIFACT_BROKEN');
      process.exit(18);
    }}
    toggleStageRawMode();
    if (!STAGE_RAW_MODE || !elements['stage-inspector'].innerHTML.includes('insp-raw')) {{
      console.error('STAGE_ARTIFACT_RAW_BROKEN');
      process.exit(18);
    }}
    toggleStageRawMode();
    returnToStageOverview();
    if (STAGE_MODE !== 'overview' || (elements['stage-overview'] && elements['stage-overview'].style.display === 'none')) {{
      console.error('STAGE_OVERVIEW_RESTORE_BROKEN');
      process.exit(18);
    }}
  }}
}}

// Interactive test 5: open lightbox + toggle side-by-side when evidence images exist
let sampleImgs = [];
for (const k of Object.keys(WS.details || {{}})) {{
  const im = (WS.details[k] && WS.details[k].evidence_images) || [];
  if (im.length > 0) {{ sampleImgs = im; break; }}
}}
if (sampleImgs.length > 0 && elements['lb-body']) {{
  openLightbox(sampleImgs, 0);
  if (!elements['lb-body'].innerHTML || elements['lb-body'].innerHTML.trim().length < 10) {{
    console.error('LIGHTBOX_OPEN_BROKEN');
    process.exit(10);
  }}
  toggleLightboxSbs();
  if (!elements['lb-body'].innerHTML || elements['lb-body'].innerHTML.trim().length < 10) {{
    console.error('LIGHTBOX_SBS_BROKEN');
    process.exit(10);
  }}
  closeLightbox();
  if (clickFns.length > 0 && ACTIVE_ROUND && ((WS.details[ACTIVE_ROUND] && WS.details[ACTIVE_ROUND].evidence_images) || []).length > 0) {{
    elements['lb-body'].innerHTML = '';
    const mockLbBtn = {{
      dataset: {{ action: 'open-lightbox', idx: '0', stop: '1' }},
      closest(sel) {{
        if (sel === '[data-action]' || sel === '[data-stop="1"]') return this;
        return null;
      }},
    }};
    clickFns.forEach(fn => fn({{ target: mockLbBtn, stopPropagation() {{}}, preventDefault() {{}} }}));
    if (!elements['lb-body'].innerHTML || elements['lb-body'].innerHTML.trim().length < 10) {{
      console.error('DELEGATED_LIGHTBOX_CLICK_BROKEN');
      process.exit(14);
    }}
    closeLightbox();
  }}
}}

// Interactive test 6: delegated row click & data-stop="1" isolation
if (dKeys.length > 1 && clickFns.length > 0) {{
  const firstRound = dKeys[0];
  const otherRound = dKeys[dKeys.length - 1];
  selectRound(firstRound);
  const mockRow = {{ dataset: {{ round: otherRound }} }};
  const mockStopBtn = {{
    dataset: {{ stop: '1' }},
    closest(sel) {{
      if (sel.includes('[data-stop="1"]')) return this;
      if (sel.includes('tr.clickable')) return mockRow;
      return null;
    }},
  }};
  clickFns.forEach(fn => fn({{ target: mockStopBtn, stopPropagation() {{}}, preventDefault() {{}} }}));
  if (ACTIVE_ROUND !== firstRound) {{
    console.error('DATA_STOP_BUBBLED_TO_ROW:', ACTIVE_ROUND);
    process.exit(12);
  }}
  const mockPlainTd = {{
    dataset: {{}},
    closest(sel) {{
      if (sel.includes('tr.clickable')) return mockRow;
      return null;
    }},
  }};
  clickFns.forEach(fn => fn({{ target: mockPlainTd, stopPropagation() {{}}, preventDefault() {{}} }}));
  if (ACTIVE_ROUND !== otherRound) {{
    console.error('DELEGATED_ROW_CLICK_BROKEN:', ACTIVE_ROUND);
    process.exit(13);
  }}
}}

if ({has_symp}) {{
  for (const sv of ['dossier', 'dialogue', 'genes']) {{
    inspectSymposiumView(sv);
    const sh = (elements['stage-inspector'] && elements['stage-inspector'].innerHTML) || '';
    const stxt = stripProse(sh);
    if (STAGE_MODE !== 'symposium' || sh.trim().length < 80 || /\\bundefined\\b|\\bNaN\\b/.test(stxt)) {{
      console.error('SYMPOSIUM_VIEW_BROKEN:', sv);
      process.exit(5);
    }}
  }}
  returnToStageOverview();
  if (STAGE_MODE !== 'overview') {{
    console.error('SYMPOSIUM_RETURN_OVERVIEW_BROKEN');
    process.exit(5);
  }}
}}
console.log('DOM_VERIFY_OK:', required.map(id => id + '=' + elements[id].innerHTML.length).join(' '));
"""
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as tf:
        tf.write(harness)
        tmp_path = Path(tf.name)
    try:
        res = subprocess.run(["node", str(tmp_path)], capture_output=True, text=True, timeout=20)
        if res.returncode != 0:
            raise RuntimeError(f"Dashboard JS verification FAILED:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
        print(res.stdout.strip())
    finally:
        tmp_path.unlink(missing_ok=True)


def _render_exploration_cards_html(exp: dict) -> str:
    raw_anchor = exp.get("benchmark_anchor")
    if isinstance(raw_anchor, dict):
        anchor_name = str(raw_anchor.get("name") or "未指定标杆")
        mechs = raw_anchor.get("mechanisms") or []
    elif isinstance(raw_anchor, str) and raw_anchor.strip():
        anchor_name = raw_anchor.strip()
        mechs = []
    else:
        anchor_name = "未指定标杆"
        mechs = []
    scenarios = exp.get("scenarios") or []
    constraints = exp.get("hard_constraints") or []

    mech_li = "".join(f'<li data-prose="1">{esc(m)}</li>' for m in mechs) or "<li>暂无提炼技法</li>"
    scen_li = "".join(f'<li data-prose="1">{esc(s)}</li>' for s in scenarios) or "<li>暂无场景条目</li>"
    cons_li = "".join(f'<li data-prose="1">{esc(c)}</li>' for c in constraints) or "<li>暂无硬约束条目</li>"

    return f"""
    <div class="exp-grid">
      <div class="exp-card">
        <div class="exp-card-title"><span class="tag tag-purple">标杆锚点</span> <span data-prose="1">{esc(anchor_name)}</span></div>
        <ul>{mech_li}</ul>
      </div>
      <div class="exp-card">
        <div class="exp-card-title"><span class="tag tag-exp">场景地图</span> 核心与高危边界场景</div>
        <ul>{scen_li}</ul>
      </div>
      <div class="exp-card">
        <div class="exp-card-title"><span class="tag tag-discard">硬约束红线</span> 不可违背的物理与工程底线</div>
        <ul>{cons_li}</ul>
      </div>
    </div>"""


def build_html(ws: dict, title_override: str = "") -> tuple[str, list[str], bool]:
    project = title_override or ws["project"]
    is_pre_v0 = bool(ws.get("is_pre_v0"))
    phase = ws.get("phase") or ("exploring" if is_pre_v0 else "iterating")
    mode_label = {
        "recipe": "迭代可复用配方",
        "prompt": "迭代可复用配方（提示词）",
        "artifact": "直接增量迭代成品",
        "hybrid": "配方 + 成品混合",
        "research": "研究探索模式",
    }.get(ws["iteration_mode"], ws["iteration_mode"])

    phase_labels = {
        "exploring": ("🧭 探索对齐中", "tag-exp"),
        "v0_building": ("🛠️ V0 产出中", "tag-warn"),
        "v0_reviewing": ("🔍 V0 盲审中", "tag-warn"),
        "iterating": ("🔄 自主迭代中", "tag-exp"),
        "deep_reflection": ("🧠 深度反思中", "tag-purple"),
        "converged": ("✅ 已收敛达标", "tag-keep"),
        "falsified": ("🧪 科学证伪收官", "tag-warn"),
    }
    phase_text, phase_cls = phase_labels.get(phase, (phase, "tag-exp"))

    detail_keys = list(ws["details"].keys())
    rounds = ws.get("rounds") or []
    best_name = ws.get("best_checkpoint") or ""
    best_round = next((r for r in rounds if r["round"] == best_name), None)
    initial_round = best_name if best_name in ws["details"] else (detail_keys[-1] if detail_keys else "")

    # Anchor KPI & Executive Decision Strip strictly to best_checkpoint (strict-first merge!)
    kpi_ssr, kpi_acc, kpi_hf, kpi_personas, kpi_gate = 0.0, 0.0, 0, 0, "REVIEW"
    best_blockers: list[dict] = []
    best_summary_prefix = ""
    best_summary_line = ""

    if not is_pre_v0:
        if best_name and best_name in ws["details"] and ws["details"][best_name]["candidates"]:
            c0 = ws["details"][best_name]["candidates"][0]
            kpi_ssr = c0["ssr_mean"]
            kpi_acc = c0["accept_pct"]
            kpi_personas = len(c0["personas"])
            best_blockers = _collect_blockers_from_cand(c0)
            rev_hf = len(best_blockers)
            rev_gate = str(c0.get("verdict") or "").upper()
            if best_round:
                led_gate = str(best_round.get("gate_verdict") or "").upper()
                led_hf = _safe_int(best_round.get("hard_defect_count"), 0)
                kpi_gate, kpi_hf = _strict_reconcile_gate(led_gate, led_hf, rev_gate, rev_hf)
            else:
                kpi_gate, kpi_hf = _strict_reconcile_gate("", None, rev_gate, rev_hf)
        elif best_round:
            kpi_ssr = best_round["ssr_core"]
            kpi_acc = best_round["accept_pct"]
            kpi_personas = _safe_int(best_round.get("persona_count"), 0)
            kpi_hf = _safe_int(best_round.get("hard_defect_count"), 0)
            kpi_gate = best_round.get("gate_verdict") or "REVIEW"
            best_blockers = list(best_round.get("review_blockers") or [])
        elif initial_round and ws["details"][initial_round]["candidates"]:
            c0 = ws["details"][initial_round]["candidates"][0]
            kpi_ssr = c0["ssr_mean"]
            kpi_acc = c0["accept_pct"]
            kpi_personas = len(c0["personas"])
            best_blockers = _collect_blockers_from_cand(c0)
            kpi_gate, kpi_hf = _strict_reconcile_gate("", None, str(c0.get("verdict") or "").upper(), len(best_blockers))

        if best_round:
            if best_round.get("design_summary") or best_round.get("change_plain"):
                best_summary_prefix = "本版核心思路："
                best_summary_line = str(best_round.get("design_summary") or best_round.get("change_plain") or "").strip()
            elif best_round.get("single_change"):
                best_summary_prefix = "最新主改动："
                sc_raw = str(best_round.get("single_change") or "").strip()
                best_summary_line = sc_raw[:90] + ("…" if len(sc_raw) > 90 else "")
        elif initial_round and ws["details"].get(initial_round, {}).get("candidates"):
            best_summary_line = f"当前为 {initial_round} 单轮独立盲审报告，共 {kpi_personas} 位独立角色参评。"

    expect_personas = bool(
        initial_round
        and ws["details"].get(initial_round, {}).get("candidates")
        and any(c.get("personas") for c in ws["details"][initial_round]["candidates"])
    )

    ws["initial_round"] = initial_round
    payload_json = json.dumps(ws, ensure_ascii=False).replace("</", "<\\/")

    # --- 1. Pre-V0 Pipeline Stepper ---
    stepper_html = ""
    if is_pre_v0:
        steps = [
            ("目标对齐", "done"),
            ("Pre-V0 探索", "active" if phase == "exploring" else "done"),
            ("V0 产出", "active" if phase == "v0_building" else ("done" if phase == "v0_reviewing" else "todo")),
            ("V0 盲审", "active" if phase == "v0_reviewing" else "todo"),
        ]
        step_items = []
        for idx, (lbl, st) in enumerate(steps):
            icon = "✓" if st == "done" else ("●" if st == "active" else str(idx + 1))
            step_items.append(f'<div class="step step-{st}"><span class="step-dot">{icon}</span><span>{esc(lbl)}</span></div>')
        stepper_html = f'<div class="stepper">{"".join(step_items)}</div>'

    # --- 2 & 4. Unified Row 2: Compact Executive Strip + Inline KPIs ---
    ssr_cls = "green" if kpi_ssr >= 3.8 else ("yellow" if kpi_ssr >= 3.2 else "red")
    acc_cls = "green" if kpi_acc >= 75 else ("yellow" if kpi_acc >= 50 else "red")
    hf_cls = "green" if kpi_hf == 0 else "red"
    planned_p = len(ws.get("pre_v0_personas") or [])

    if is_pre_v0:
        inline_kpis_html = f"""
      <div class="inline-kpis">
        <div class="ikpi"><div class="ikpi-lbl"><span class="tip" data-tip="SSR（语义锚点评分，1~5分）：L1 不可用 ~ L5 行业顶级标杆">综合体验分</span></div><div class="ikpi-val muted-val">待首测</div></div>
        <div class="ikpi"><div class="ikpi-lbl"><span class="tip" data-tip="终态给出认可（accept）的独立角色占比">最终认可率</span></div><div class="ikpi-val muted-val">待首测</div></div>
        <div class="ikpi"><div class="ikpi-lbl">熔断红线</div><div class="ikpi-val muted-val">待首测</div></div>
        <div class="ikpi"><div class="ikpi-lbl">实验规模</div><div class="ikpi-val blue">0/{ws["max_rounds"]} 轮 · {planned_p} 角</div></div>
      </div>"""
    else:
        acc_tip = (
            f"终态均未否决，但仍有 {kpi_hf} 处流程缺口待补齐"
            if (kpi_acc >= 99.9 and kpi_hf > 0)
            else "终态给出认可（accept）的独立角色占比"
        )
        inline_kpis_html = f"""
      <div class="inline-kpis">
        <div class="ikpi"><div class="ikpi-lbl"><span class="tip" data-tip="SSR（语义锚点评分，1~5分）：L1 不可用 ~ L5 行业顶级标杆">最佳版体验分</span></div><div class="ikpi-val {ssr_cls}">{kpi_ssr:.2f}<span class="ikpi-unit">/5</span></div></div>
        <div class="ikpi"><div class="ikpi-lbl"><span class="tip" data-tip="{esc(acc_tip)}">最终认可率</span></div><div class="ikpi-val {acc_cls}">{kpi_acc:.1f}%</div></div>
        <div class="ikpi"><div class="ikpi-lbl"><span class="tip" data-tip="硬约束失败 / 事实编造 / 前后矛盾，一票否决项">熔断红线</span></div><div class="ikpi-val {hf_cls}">{kpi_hf} 项</div></div>
        <div class="ikpi"><div class="ikpi-lbl">实验规模</div><div class="ikpi-val blue">{len(rounds) or 1}/{ws["max_rounds"]} 轮 · {kpi_personas} 角</div></div>
      </div>"""

    exec_sub_html = ""
    exec_blockers_html = ""
    if is_pre_v0:
        exec_pill_cls = "exec-pill-blue"
        exec_pill_txt = "🧭 探索中 / 待首测"
        cons_n = len((ws.get("exploration") or {}).get("hard_constraints") or [])
        exec_summary = f"已完成目标对齐与制作前探索（锁定 {planned_p} 位独立盲审角色 · {cons_n} 条硬约束红线），待 V0 首测刷新真实评分。"
    elif kpi_gate == "PASS" and kpi_hf == 0:
        exec_pill_cls = "exec-pill-green"
        exec_pill_txt = f"✅ {best_name} 可交付"
        exec_summary = f"当前最佳版 {best_name} 已达标可交付 · 零熔断红线"
        if best_summary_line:
            exec_sub_html = f'<div class="exec-sub" data-prose="1">{esc(best_summary_prefix)}{esc(best_summary_line)}</div>'
    else:
        exec_pill_cls = "exec-pill-red"
        exec_pill_txt = f"⚠️ {best_name} 暂不可上线"
        if kpi_hf > 0:
            exec_summary = f"当前最佳版 {best_name} 存在 {kpi_hf} 处待解决阻塞项"
        else:
            exec_summary = f"当前最佳版 {best_name} 尚未通过最终准入门禁（{esc(kpi_gate)}）"
        if best_summary_line:
            exec_sub_html = f'<div class="exec-sub" data-prose="1">{esc(best_summary_prefix)}{esc(best_summary_line)}</div>'
        if best_blockers:
            shown = best_blockers[:3]
            items_html = []
            for b in shown:
                full_blocker = f'[{b["category"]}] {b["text"]}'
                items_html.append(
                    f'<button type="button" class="blocker-item" title="{esc(full_blocker)}" data-action="jump-p0" data-round="{esc(best_name)}">'
                    f'<span class="tag tag-discard">{esc(b["category"])}</span>'
                    f'<span class="blocker-txt" data-prose="1">{esc(b["text"])}</span>'
                    f'</button>'
                )
            more = f'<button type="button" class="blocker-more" data-action="jump-p0" data-round="{esc(best_name)}">+ 其余 {len(best_blockers) - 3} 项（查看 P0 清单）</button>' if len(best_blockers) > 3 else ""
            exec_blockers_html = f'<div class="blocker-list blocker-inline">{"".join(items_html)}{more}</div>'
        elif kpi_hf > 0:
            exec_blockers_html = f'<div class="exec-ok red" style="margin-top:4px">账本硬检记有 {kpi_hf} 项未解决硬伤（请核查 P0 清单）</div>'

    # --- 3. Restrained Data Conflict Notice (folded into Row 2 footer) ---
    exec_conflict_footer_html = ""
    all_conflicts = ws.get("data_conflicts") or []
    if all_conflicts:
        best_conflicts = [c for c in all_conflicts if c.get("round") == best_name]
        hist_conflicts = [c for c in all_conflicts if c.get("round") != best_name]
        gate_cn_map = {"PASS": "达标", "FAIL": "待修", "REVIEW": "待复核", "": "未记录"}

        if best_conflicts:
            bc = best_conflicts[0]
            l_hf = bc.get("ledger_hf")
            l_hf_str = f"{l_hf} 项" if l_hf is not None else "未记项"
            l_gate_str = gate_cn_map.get(str(bc.get("ledger_gate") or "").upper(), str(bc.get("ledger_gate") or ""))
            r_hf = bc.get("review_hf", 0)
            r_gate_str = gate_cn_map.get(str(bc.get("review_gate") or "").upper(), str(bc.get("review_gate") or ""))
            if bc.get("stricter_side") == "ledger":
                conflict_headline = f"⚠️ 口径对齐：账本硬检记 {l_hf_str}/{l_gate_str}，盲审报告为 {r_hf} 项/{r_gate_str}，已按更严格口径展示"
            else:
                conflict_headline = f"⚠️ 口径对齐：账本记 {l_hf_str}/{l_gate_str}，盲审原始报告含 {r_hf} 项/{r_gate_str}，已按更严格口径展示"
            c_lines = "".join(f'<li data-prose="1">{esc(c["summary"])}</li>' for c in all_conflicts)
            extra_hist = f"（另含 {len(hist_conflicts)} 处历史差异）" if hist_conflicts else ""
            exec_conflict_footer_html = f"""
    <div class="exec-conflict-footer" id="conflict-banner">
      <div class="conflict-title">{esc(conflict_headline)}</div>
      <details class="conflict-details">
        <summary>查看字段差异明细{extra_hist}</summary>
        <ul>{c_lines}</ul>
      </details>
    </div>"""
        else:
            h_lines = "".join(f'<li data-prose="1">{esc(c["summary"])}</li>' for c in hist_conflicts)
            exec_conflict_footer_html = f"""
    <details class="conflict-muted conflict-inline" id="conflict-banner">
      <summary>ℹ️ 历史轮次存在 {len(hist_conflicts)} 处口径差异（不影响当前最佳版 {esc(best_name)}）· 点击展开</summary>
      <ul>{h_lines}</ul>
    </details>"""

    exec_strip_html = f"""
  <div class="exec-strip exec-compact" id="exec-strip">
    <div class="exec-left">
      <div class="exec-summary">{esc(exec_summary)}</div>
      {exec_sub_html}
      {exec_blockers_html}
    </div>
    <div class="exec-right">{inline_kpis_html}</div>
    {exec_conflict_footer_html}
  </div>"""

    kpi_html = ""
    conflict_banner_html = ""

    # --- 5. Primary Visual Navigation Hub: Master Topology SVG + Docked Full-Width Inline Stage (#topo-stage) ---
    required_ids: list[str] = ["exec-strip"]
    exp_data = ws.get("exploration")
    pre_personas = ws.get("pre_v0_personas") or []
    has_scouts = bool(exp_data and (exp_data.get("scouts") or []))
    has_symps = bool(ws.get("symposiums"))
    has_master_topo = bool(has_scouts or has_symps or detail_keys or (is_pre_v0 and pre_personas))
    if has_scouts or has_symps or detail_keys:
        required_ids.append("master-topo-svg")
    if has_master_topo:
        required_ids.append("topo-stage")

    exp_sub_html = ""
    if exp_data:
        brief_btn = f'<button type="button" class="link-pill" data-action="inspect-artifact" data-stop="1" data-key="{esc(ws["brief_relpath"])}">📋 阅读完整开工简报</button>' if ws.get("brief_relpath") else ""
        if is_pre_v0:
            exp_sub_html = f"""
      <div class="stage-subcard" id="exploration-section">
        <div class="section-head" style="margin-bottom:10px">
          <div>
            <h3>📋 制作前探索简报（标杆锚点 · 场景地图 · 硬约束红线）</h3>
            <div class="section-desc">Pre-V0 并发侦察收敛结果，V0 主笔据此开工</div>
          </div>
          <div>{brief_btn}</div>
        </div>
        {_render_exploration_cards_html(exp_data)}
      </div>"""
        else:
            exp_sub_html = f"""
      <details class="exp-sub-details" id="exploration-section">
        <summary class="details-summary">
          <div>
            <span style="font-size:13.5px;font-weight:650">📋 制作前探索摘要（标杆锚点 · 场景地图 · 硬约束红线）</span>
            <span class="section-desc" style="margin-left:8px;display:inline">点击展开查看标杆锚点、场景地图与硬约束</span>
          </div>
          <div>{brief_btn}</div>
        </summary>
        <div style="margin-top:12px">{_render_exploration_cards_html(exp_data)}</div>
      </details>"""

    pre_personas_html = ""
    if is_pre_v0 and pre_personas:
        p_cards = []
        for p in pre_personas:
            p_cards.append(f"""
          <div class="pre-p-card">
            <div class="pre-p-head">
              <div><strong>{esc(p.get("name") or p.get("id"))}</strong> <span class="tag tag-exp">{esc(p.get("tag") or "独立角色")}</span></div>
              <span class="tag tag-warn">待评测</span>
            </div>
            <div class="pre-p-pain" data-prose="1">核心痛点：{esc(p.get("pain_point") or "待补充")}</div>
          </div>""")
        pre_personas_html = f"""
      <div class="stage-subcard" id="pre-personas-section">
        <div class="section-head" style="margin-bottom:10px">
          <div>
            <h3>👥 独立盲审角色席位（待 V0 首测）</h3>
            <div class="section-desc">1 角色 = 1 位独立盲审评委，互相制衡；V0 产出后自动激活盲审打分</div>
          </div>
        </div>
        <div class="pre-p-grid">{"".join(p_cards)}</div>
      </div>"""

    # Build round overview content inside #stage-overview
    round_overview_html = ""
    if detail_keys:
        required_ids.extend(["summary-table", "ret-svg", "persona-matrix", "tier-grid"])
        if any(ws["details"][k]["arena"] for k in detail_keys):
            required_ids.append("arena-grid")

        round_overview_html = f"""
      <div class="stage-subcard">
        <div class="section-head" style="margin-bottom:10px">
          <div>
            <h3 id="detail-heading">📊 候选总览</h3>
            <div class="section-desc" id="detail-sub">汇总本轮参与盲审的候选版本核心指标、方向校验与准入状态</div>
          </div>
        </div>
        <div style="overflow-x:auto"><table id="summary-table"></table></div>
      </div>

      <div class="stage-subcard">
        <div class="section-head" style="margin-bottom:10px">
          <div>
            <h3 id="matrix-heading">📈 逐段体验与角色盲审矩阵</h3>
            <div class="section-desc">实线 = <strong style="color:var(--green)">顺畅认可率（仅认可）</strong>，虚线 = <strong style="color:var(--accent)">未放弃留存率（含遇阻）</strong>；下方合并展示角色 L1–L5 评分分布、分段体验与核心总评</div>
          </div>
        </div>
        <div class="tabs" id="unified-cand-tabs"></div>
        <div class="chart-box">
          <svg id="ret-svg" viewBox="0 0 920 266" style="width:100%;max-height:276px;display:block"></svg>
          <div class="legend" id="ret-legend"></div>
        </div>
        <div id="persona-matrix" class="persona-matrix" style="margin-top:14px"></div>
      </div>

      <div class="stage-subcard" id="evidence-section" style="display:none">
        <div class="section-head" style="margin-bottom:10px">
          <div>
            <h3 id="evidence-heading">📸 Subagent 工作现场与视觉证据</h3>
            <div class="section-desc">点击缩略图打开全屏灯箱；若同时存在当前版与主标杆截图，可在灯箱中开启「并排对照」</div>
          </div>
        </div>
        <div id="evidence-gallery" class="evidence-grid"></div>
      </div>

      <div class="stage-subcard" id="arena-section" style="display:none">
        <div class="section-head" style="margin-bottom:10px">
          <div>
            <h3>⚔️ 匿名 1v1 对照竞技场</h3>
            <div class="section-desc">候选版 vs 上一最佳版 / 外部真实标杆 · 去标识化盲测，防止内部自评分数膨胀</div>
          </div>
        </div>
        <div id="arena-grid" class="arena-grid"></div>
      </div>

      <div class="stage-subcard" id="tier-section">
        <div class="section-head" style="margin-bottom:10px">
          <div>
            <h3 id="tier-heading">🎯 归因与下轮动作</h3>
            <div class="section-desc">从本轮盲审证据直接提炼下一轮唯一主改动靶子，绝不提前写死后续计划</div>
          </div>
        </div>
        <div id="tier-grid" class="tier-grid"></div>
      </div>
      {exp_sub_html}"""
    else:
        round_overview_html = f"{exp_sub_html}{pre_personas_html}"

    master_topo_html = ""
    if has_master_topo:
        master_topo_html = f"""
  <div class="section" id="master-topo-section">
    <div class="section-head" style="margin-bottom:12px">
      <div>
        <h2>🧭 全链路 Agent 协作拓扑</h2>
        <div class="section-desc">点击任意圆形 Agent 或 📄 产物胶囊，直接在下方全宽主舞台查看详情（拓扑始终完整可见）</div>
      </div>
      <div id="master-topo-switcher" class="master-topo-switcher"></div>
    </div>
    <div class="chart-box" style="padding:12px 14px;overflow-x:auto">
      <svg id="master-topo-svg" viewBox="0 0 {"1140" if has_scouts else "960"} 260" style="width:100%;max-height:520px;display:block"></svg>
    </div>
    <div class="topo-stage" id="topo-stage">
      <div class="stage-bar">
        <div class="stage-breadcrumb" id="stage-breadcrumb"></div>
        <div class="stage-actions" id="stage-actions"></div>
      </div>
      <div class="stage-body">
        <div id="stage-overview">{round_overview_html}</div>
        <div id="stage-inspector" style="display:none"></div>
      </div>
    </div>
  </div>"""
    elif round_overview_html:
        master_topo_html = f'<div class="section">{round_overview_html}</div>'

    # --- 6. Evolution Overview (Below Master Topology + Stage) ---
    evo_html = ""
    if ws["has_evolution"]:
        required_ids.extend(["evo-svg", "ledger-tbl"])
        evo_html = f"""
  <div class="section" id="evo-section">
    <div class="section-head">
      <div>
        <h2>📈 多轮演进总览（V0 → Vn 曲线与诚实账本）</h2>
        <div class="section-desc">点击曲线节点或表格行切入顶部主舞台 · <span class="tip" data-tip="「保留」仅表示比上一最佳版更好；「达标」才代表通过全部绝对准入门禁且零硬伤">区分「保留」与「达标」</span></div>
      </div>
      <div class="chart-head-bar">
        <span class="muted" style="font-size:12px">🖱️ 框选过滤：在曲线上横向拖拽可限定轮次区间</span>
        <span id="brush-header-pill"></span>
      </div>
    </div>
    <div class="chart-box" style="margin-bottom:14px;position:relative">
      <svg id="evo-svg" viewBox="0 0 960 265" style="width:100%;max-height:275px;display:block;user-select:none;cursor:crosshair"></svg>
    </div>
    <div class="ledger-toolbar" id="ledger-toolbar">
      <div class="filter-chips" id="ledger-filters">
        <button type="button" class="chip active" data-f="all">全部</button>
        <button type="button" class="chip" data-f="key">关键拐点</button>
        <button type="button" class="chip" data-f="discard">失败/回滚</button>
        <button type="button" class="chip" data-f="defect">有硬伤</button>
        <button type="button" class="chip" data-f="reflect">深度反思</button>
      </div>
      <div class="toolbar-right">
        <span id="brush-pill"></span>
        <button type="button" class="ctrl-btn" id="ledger-sort-btn" data-action="toggle-ledger-sort">{"⇅ 倒序" if len(rounds) >= 15 else "⇅ 正序"}</button>
        <button type="button" class="ctrl-btn" id="ledger-best-btn" data-action="jump-best-round">★ 跳至最佳版</button>
        <input id="ledger-search" class="search-input" type="search" placeholder="搜索轮次 / 改动 / 假设 / 反思…" />
      </div>
    </div>
    <div class="pager pager-top" id="ledger-pager-top"></div>
    <div style="overflow-x:auto"><table id="ledger-tbl"></table></div>
    <div class="pager" id="ledger-pager"></div>
  </div>"""

    # Symposiums are now unified into #master-topo-svg (middle amber bracket) + #topo-stage inspector
    symposium_html = ""

    stop_row = f'<div><span>🛑 停止条件：</span><strong>{esc(_humanize_display_text(ws["stop_criteria"]))}</strong></div>' if ws.get("stop_criteria") else ""
    scope_actions = []
    if ws.get("brief_relpath"):
        scope_actions.append(f'<button type="button" class="link-pill" data-action="inspect-artifact" data-scroll="1" data-key="{esc(ws["brief_relpath"])}">📋 开工简报</button>')
    if ws.get("program_relpath"):
        scope_actions.append(f'<button type="button" class="link-pill" data-action="inspect-artifact" data-scroll="1" data-key="{esc(ws["program_relpath"])}">📜 实验宪法</button>')
    if ws.get("root_samples"):
        scope_actions.append(f'<a class="link-pill" href="{esc(ws["root_samples"])}" target="_blank" rel="noopener">🧪 样本明细</a>')
    scope_actions_html = f'<div style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap">{"".join(scope_actions)}</div>' if scope_actions else ""

    header_meta_line = (
        f'当前阶段 {esc(phase_text)} · 进度 0 / {ws["max_rounds"]} 轮'
        if is_pre_v0
        else f'轮次进度 {len(rounds) or 1} / {ws["max_rounds"]} 轮 · 核心目标：{esc(_first_sentence(ws["primary_target"], 56))}'
    )

    gate_hdr_html = (
        f'<span class="tag {phase_cls}">{esc(phase_text)}</span>'
        if is_pre_v0
        else f'<strong style="color:var(--purple);font-size:16px">{esc(best_name)}</strong> <span class="{"green" if (kpi_gate == "PASS" and kpi_hf == 0) else "red"}" style="font-weight:700">({"达标" if (kpi_gate == "PASS" and kpi_hf == 0) else "待修"})</span>'
    )

    scope_popover_html = f"""<details class="scope-popover">
      <summary class="link-pill scope-toggle">🎯 评审范围与停止条件</summary>
      <div class="scope-popover-body">
        <div><span>🎯 核心评审物：</span><strong>{esc(ws["primary_target"])}</strong></div>
        <div><span>🚫 非重点/仅载体：</span><strong>{esc(ws["out_of_scope"])}</strong></div>
        {stop_row}
      </div>
    </details>"""

    body_html = f"""<div class="wrap">
  <header class="top-header">
    <div class="top-header-left">
      <div class="top-title-row">
        <h1>{esc(project)}</h1>
        <span class="exec-pill {exec_pill_cls}">{exec_pill_txt}</span>
      </div>
      <div class="top-meta-row">
        <span>{esc(mode_label)} · 上限 {ws["max_rounds"]} 轮</span>
        {scope_popover_html}
        {"".join(scope_actions)}
      </div>
    </div>
  </header>

  {stepper_html}
  {exec_strip_html}
  {master_topo_html}
  {evo_html}
  {symposium_html}
</div>"""

    assets_dir = Path(__file__).resolve().parent / "dashboard_assets"
    tpl_text = (assets_dir / "template.html").read_text(encoding="utf-8")
    css_text = (assets_dir / "style.css").read_text(encoding="utf-8")
    js_text = (assets_dir / "app.js").read_text(encoding="utf-8")

    html_out = (
        tpl_text
        .replace("__TITLE__", esc(project))
        .replace("__CSS__", css_text)
        .replace("__BODY__", body_html)
        .replace("__PAYLOAD_JSON__", payload_json)
        .replace("__JS__", js_text)
    )
    return html_out, required_ids, expect_personas

def main() -> int:
    ap = argparse.ArgumentParser(description="Render unified, DOM-verified HTML dashboard (agent-iter-craft)")
    ap.add_argument("target_dir", nargs="?", help="Experiment dir (with ledger.json) or single round dir (with review.json)")
    ap.add_argument("--dir", dest="dir_flag", help="Alias for target_dir")
    ap.add_argument("--out", help="Output HTML path (default: <target_dir>/dashboard.html)")
    ap.add_argument("--title", default="", help="Optional custom page title")
    ap.add_argument("--max-embed-kb", type=int, default=400, help="Max total KB budget for embedded text artifacts (default: 400)")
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

    ws = load_workspace(td, max_embed_kb=args.max_embed_kb)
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
