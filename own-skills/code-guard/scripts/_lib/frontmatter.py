from __future__ import annotations
"""Zero-dependency YAML frontmatter parser & serializer for postmortem case cards (Python 3.9+ stdlib only)."""

import json
import re
from typing import Dict, List, Optional, Sequence, Tuple

FRONTMATTER_KEY_ORDER: Tuple[str, ...] = (
    "id",
    "domain",
    "severity",
    "severity_calibrated",
    "scope",
    "stack_tags",
    "status",
    "cluster",
    "one_liner",
    "file_globs",
    "diff_patterns",
    "keywords",
    "l1_check",
    "created_at",
    "last_reviewed_at",
)

_KEY_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$")
_SIMPLE_SAFE_SCALAR_RE = re.compile(r"^[A-Za-z0-9_./@-]+$")
_YAML_RESERVED_WORDS = {"true", "false", "null", "yes", "no", "on", "off", "~"}


def _parse_scalar(raw: str) -> object:
    val = raw.strip()
    if val == "":
        return ""
    if val == "true":
        return True
    if val == "false":
        return False
    if val in ("null", "~"):
        return None
    if val.startswith('"') and val.endswith('"') and len(val) >= 2:
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val[1:-1]
    if val.startswith("'") and val.endswith("'") and len(val) >= 2:
        return val[1:-1].replace("''", "'")
    if (val.startswith("[") and val.endswith("]")) or (val.startswith("{") and val.endswith("}")):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            # Handle unquoted flow lists like [react, web3]
            if val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                if not inner:
                    return []
                items: List[object] = []
                for part in inner.split(","):
                    p = part.strip()
                    if p:
                        items.append(_parse_scalar(p))
                return items
    return val


def split_frontmatter(text: str) -> Tuple[Optional[Dict[str, object]], str]:
    """Split leading YAML frontmatter from Markdown body.

    Returns `(metadata_dict, body_text)`. If no valid frontmatter header exists,
    returns `(None, text)` with the original text preserved verbatim.
    """
    if not text:
        return None, text
    if not (text.startswith("---\n") or text.startswith("---\r\n")):
        return None, text

    lines = text.splitlines(keepends=True)
    if not lines:
        return None, text

    end_idx: Optional[int] = None
    for i in range(1, len(lines)):
        stripped = lines[i].rstrip("\r\n")
        if stripped == "---":
            end_idx = i
            break
    if end_idx is None:
        return None, text

    fm_lines = [ln.rstrip("\r\n") for ln in lines[1:end_idx]]
    body = "".join(lines[end_idx + 1 :])
    # Strip the single canonical blank separator line added after `---` so round-trips are byte-idempotent
    if body.startswith("\r\n"):
        body = body[2:]
    elif body.startswith("\n"):
        body = body[1:]

    data: Dict[str, object] = {}
    i = 0
    n = len(fm_lines)
    while i < n:
        line = fm_lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        m = _KEY_LINE_RE.match(line)
        if not m:
            i += 1
            continue
        key, raw_val = m.group(1), m.group(2).strip()

        # Block scalar (> or |)
        if raw_val in (">", "|", ">-", "|-", ">+", "|+"):
            folded = raw_val.startswith(">")
            i += 1
            block: List[str] = []
            while i < n:
                cur = fm_lines[i]
                if cur.strip() == "":
                    block.append("")
                    i += 1
                elif cur.startswith((" ", "\t")):
                    block.append(cur.lstrip(" \t"))
                    i += 1
                else:
                    break
            data[key] = (
                " ".join(x for x in block if x.strip()).strip()
                if folded
                else "\n".join(block).strip()
            )
            continue

        # Block list on following indented lines
        if raw_val == "":
            i += 1
            items: List[object] = []
            while i < n:
                cur = fm_lines[i]
                if cur.strip() == "":
                    i += 1
                    continue
                if cur.startswith((" ", "\t")):
                    lst = cur.lstrip(" \t")
                    if lst.startswith("- "):
                        items.append(_parse_scalar(lst[2:]))
                    elif lst == "-":
                        items.append("")
                    i += 1
                else:
                    break
            data[key] = items if items else ""
            continue

        data[key] = _parse_scalar(raw_val)
        i += 1

    return data, body


def _format_scalar(val: object, *, force_quote: bool = False) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if val is None:
        return "null"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val)
    if force_quote or not s:
        return json.dumps(s, ensure_ascii=False)
    low = s.lower()
    if low in _YAML_RESERVED_WORDS:
        return json.dumps(s, ensure_ascii=False)
    if _SIMPLE_SAFE_SCALAR_RE.match(s) and not re.match(r"^[+-]?\d+(\.\d+)?$", s):
        return s
    return json.dumps(s, ensure_ascii=False)


def serialize_frontmatter(
    meta: Dict[str, object],
    key_order: Sequence[str] = FRONTMATTER_KEY_ORDER,
) -> str:
    """Serialize metadata dict into canonical, deterministic YAML frontmatter block."""
    ordered_keys: List[str] = []
    seen = set()
    for k in key_order:
        if k in meta and k != "doc":
            ordered_keys.append(k)
            seen.add(k)
    for k in sorted(meta.keys()):
        if k not in seen and k != "doc":
            ordered_keys.append(k)

    lines: List[str] = ["---"]
    for key in ordered_keys:
        val = meta[key]
        if key == "severity_calibrated" and val is not True:
            continue
        if key in ("created_at", "last_reviewed_at") and (val is None or str(val).strip() == ""):
            continue
        if isinstance(val, list):
            if not val:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                quote_items = key in ("file_globs", "diff_patterns", "keywords")
                for item in val:
                    lines.append(f"  - {_format_scalar(item, force_quote=quote_items)}")
        elif isinstance(val, bool):
            lines.append(f"{key}: {'true' if val else 'false'}")
        else:
            force_q = key in ("one_liner", "l1_check", "created_at", "last_reviewed_at")
            lines.append(f"{key}: {_format_scalar(val, force_quote=force_q)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def upsert_frontmatter(
    markdown_text: str,
    meta: Dict[str, object],
    key_order: Sequence[str] = FRONTMATTER_KEY_ORDER,
) -> str:
    """Replace or prepend YAML frontmatter while keeping Markdown body 100% intact."""
    _, body = split_frontmatter(markdown_text)
    fm = serialize_frontmatter(meta, key_order=key_order)
    if body:
        return f"{fm}\n{body}"
    return fm
