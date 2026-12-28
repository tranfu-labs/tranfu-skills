#!/usr/bin/env python3
"""100% domain-agnostic, read-only external truth probe with SSRF protection & manual proof cache.

Python 3.9+ compatible (stdlib only). Zero hardcoded business/blockchain/vendor identifiers.
All RPC method allowlists, HTTP mode authorizations, parameter guards, and canonical public endpoints
are loaded declaratively from `references/domains/*.md` frontmatter or `--allow-methods-file` / `.code-guard/config.json`.
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from _lib.config import (
    SKILL_ROOT,
    compute_repo_endpoint_config_sha256,
    discover_domain_packs,
    is_valid_public_fqdn,
    read_config_first_party_api_hosts,
    read_config_probe_proxy,
)
from _lib.git_env import RepoReader, git_current_branch, git_run

MAX_TIMEOUT_SEC = 5.0
MAX_PROBES_LIMIT = 5
MAX_BYTES_LIMIT = 65536
MANUAL_PROOF_TTL_HOURS = 24
NAT64_NET = ipaddress.ip_network("64:ff9b::/96")

_SENSITIVE_QUERY_KEYS = {"api-key", "apikey", "api_key", "token", "secret", "key", "auth", "sig", "signature", "access_token", "password"}
_BEARER_EXCERPT_RE = re.compile(r"(?i)\b(Bearer|Basic|Token)\s+([^\s'\"`&]+)")
_SECRET_EXCERPT_RE = re.compile(
    r"(?i)((?:api[-_]?key|token|secret|authorization|password)\s*[:=]\s*)(?:'[^']*'|\"[^\"]*\"|[^\s&'\"]+)"
)
_URL_CRED_RE = re.compile(r"(https?://)([^/\s@]+)@")


def sanitize_url(raw_url: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Validate http/https URL, strip userinfo & sensitive query params, and return (clean_url, host, err)."""
    try:
        sp = urlsplit((raw_url or "").strip())
    except ValueError as exc:
        return None, None, f"INVALID_URL: {exc}"
    scheme = (sp.scheme or "").lower()
    if scheme not in ("http", "https"):
        return None, None, f"UNSUPPORTED_SCHEME: '{scheme}' (only http/https allowed)"
    host = (sp.hostname or "").strip().lower()
    if not host:
        return None, None, "INVALID_URL: missing hostname"
    netloc = host
    if sp.port is not None:
        netloc = f"{host}:{sp.port}"
    clean_q = [
        (k, v)
        for k, v in parse_qsl(sp.query, keep_blank_values=True)
        if k.strip().lower() not in _SENSITIVE_QUERY_KEYS
    ]
    clean_url = urlunsplit((scheme, netloc, sp.path or "/", urlencode(clean_q), ""))
    return clean_url, host, None


def redact_text(text: str) -> str:
    """Strip credentials, userinfo, Bearer tokens, and API keys from any command excerpt or logged string."""
    s = _URL_CRED_RE.sub(r"\1<REDACTED>@", text or "")
    s = _BEARER_EXCERPT_RE.sub(r"\1 <REDACTED>", s)
    s = _SECRET_EXCERPT_RE.sub(r"\1<REDACTED>", s)
    return s.strip()


def is_ip_ssrf_blocked(ip_str: str) -> bool:
    """Return True if IP is private, loopback, link-local, CGNAT, multicast, reserved, unspecified, or NAT64.

    Python 3.9 safe: uses `getattr(ip, 'ipv4_mapped', None) or ip` because `IPv4Address` lacks `.ipv4_mapped`.
    """
    try:
        ip_obj = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    ip_norm = getattr(ip_obj, "ipv4_mapped", None) or ip_obj
    if isinstance(ip_norm, ipaddress.IPv6Address) and ip_norm in NAT64_NET:
        return True
    if (
        (not ip_norm.is_global)
        or ip_norm.is_private
        or ip_norm.is_loopback
        or ip_norm.is_link_local
        or ip_norm.is_multicast
        or ip_norm.is_reserved
        or ip_norm.is_unspecified
    ):
        return True
    return False


def resolve_and_validate_host(host: str, port: int) -> Tuple[Optional[str], Optional[str]]:
    """Pre-resolve hostname via socket.getaddrinfo and reject if ANY returned IP fails SSRF guard."""
    if host in ("localhost", "localhost.localdomain") or host.endswith((".localhost", ".local", ".internal")):
        return None, f"SSRF_BLOCKED: disallowed local hostname '{host}'"
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        return None, f"PROBE_UNAVAILABLE: DNS resolution failed for '{host}': {exc}"
    if not infos:
        return None, f"PROBE_UNAVAILABLE: DNS returned 0 addresses for '{host}'"
    chosen_ip: Optional[str] = None
    for family, _, _, _, sockaddr in infos:
        ip_s = str(sockaddr[0])
        if is_ip_ssrf_blocked(ip_s):
            return None, f"SSRF_BLOCKED: resolved address '{ip_s}' for '{host}' is non-public/blocked"
        if chosen_ip is None:
            chosen_ip = ip_s
    return chosen_ip, None


def _get_dotted_path(data: Any, dotted_path: str) -> Tuple[bool, Any]:
    cur = data
    for seg in dotted_path.split("."):
        if isinstance(cur, list):
            if not seg.isdigit():
                return False, None
            idx = int(seg)
            if idx < 0 or idx >= len(cur):
                return False, None
            cur = cur[idx]
        elif isinstance(cur, dict):
            if seg not in cur:
                return False, None
            cur = cur[seg]
        else:
            return False, None
    return True, cur


def check_param_guards(method: str, params: Any, guards: Sequence[Dict[str, object]]) -> Optional[str]:
    """Validate declarative `probe_param_guards` invariants before sending any RPC request."""
    for g in guards:
        if str(g.get("method", "")).strip() != method:
            continue
        req = g.get("require")
        if not isinstance(req, dict):
            continue
        path = str(req.get("path", "")).strip()
        if not path:
            continue
        # Support `params.1.dryRun` (strip leading `params.` since `params` IS the root)
        rel_path = path[7:] if path.startswith("params.") else path
        found, actual = _get_dotted_path(params, rel_path)
        if "equals" in req:
            expected = req["equals"]
            if (not found) or actual != expected:
                return f"PARAM_GUARD_FAILED: method '{method}' requires {path} == {expected!r} (got {actual!r})"
    return None


def load_probe_policy(
    *,
    probe_profile: str = "",
    allow_methods_file: str = "",
    repo: Optional[Path] = None,
    policy_ref: Optional[str] = None,
    audit_mode: bool = False,
    skill_root: Path = SKILL_ROOT,
) -> Dict[str, object]:
    """Load declarative probe allowlists, param guards, canonical URLs, and proxy policy."""
    allow_methods: Set[str] = set()
    allow_http_modes: Set[str] = set()
    param_guards: List[Dict[str, object]] = []
    canonical_urls: Dict[str, str] = {}
    trusted_hosts: Set[str] = set()
    proxy_mode = "direct"
    proxy_allowed_hosts: Set[str] = set()

    # 1. Domain packs
    want_profile = (probe_profile or "").strip().lower()
    for pack in discover_domain_packs(skill_root):
        dom = str(pack.get("domain", "")).lower()
        aliases = {str(a).lower() for a in (pack.get("domain_aliases") or [])}
        if want_profile and want_profile != dom and want_profile not in aliases:
            continue
        if not want_profile and not allow_methods_file:
            # When neither profile nor file specified, load all installed packs' canonical/allowlists
            pass
        for m in pack.get("probe_allow_methods", []) or []:
            allow_methods.add(str(m))
        for hm in pack.get("allow_http_modes", []) or []:
            allow_http_modes.add(str(hm).lower())
        for pg in pack.get("probe_param_guards", []) or []:
            if isinstance(pg, dict):
                param_guards.append(pg)
        for k, u in (pack.get("canonical_probe_urls") or {}).items():
            canonical_urls[str(k)] = str(u)
            _, h, err = sanitize_url(str(u))
            if h and not err:
                trusted_hosts.add(h)

    # 2. Optional external JSON allow-methods file
    if allow_methods_file:
        p = Path(allow_methods_file)
        if p.is_file():
            try:
                raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                if isinstance(raw, dict):
                    for m in raw.get("probe_allow_methods", []) or []:
                        allow_methods.add(str(m))
                    for hm in raw.get("allow_http_modes", []) or []:
                        allow_http_modes.add(str(hm).lower())
                    for pg in raw.get("probe_param_guards", []) or []:
                        if isinstance(pg, dict):
                            param_guards.append(pg)
                    for k, u in (raw.get("canonical_probe_urls") or {}).items():
                        canonical_urls[str(k)] = str(u)
                        _, h, err = sanitize_url(str(u))
                        if h and not err:
                            trusted_hosts.add(h)
            except (OSError, json.JSONDecodeError):
                pass

    # 3. Repo config policy (strictly bound to policy_ref when audit_mode=True!)
    if repo is not None and repo.is_dir():
        reader: Optional[RepoReader] = None
        eff_ref = policy_ref if (policy_ref and policy_ref != "WORKTREE") else None
        if audit_mode:
            if not eff_ref:
                raise RuntimeError("AUDIT_SHA_UNRESOLVED: --audit-mode requires --policy-ref <base_sha>.")
            reader = RepoReader(repo, ref=eff_ref, audit_mode=True)
        elif eff_ref:
            reader = RepoReader(repo, ref=eff_ref, audit_mode=False)

        proxy_cfg = read_config_probe_proxy(repo, reader=reader, ref=eff_ref)
        proxy_mode = str(proxy_cfg.get("probe_proxy_mode", "direct"))
        for h in proxy_cfg.get("probe_allowed_hosts", []) or []:
            proxy_allowed_hosts.add(str(h).lower())
            trusted_hosts.add(str(h).lower())
        for hm in proxy_cfg.get("allow_http_modes", []) or []:
            allow_http_modes.add(str(hm).lower())
        for h in read_config_first_party_api_hosts(repo, reader=reader, ref=eff_ref):
            trusted_hosts.add(h.lower())

        # Also extract trusted endpoint hosts from base_sha .env.example / .env.template if present
        for tpl_name in (".env.example", ".env.template", ".env.sample"):
            txt = reader.read(eff_ref, tpl_name) if reader is not None else (
                (repo / tpl_name).read_text(encoding="utf-8", errors="replace") if (repo / tpl_name).is_file() else None
            )
            if txt:
                for u_match in re.findall(r"https?://[^\s'\"`<>]+", txt):
                    _, h, err = sanitize_url(u_match)
                    if h and not err and is_valid_public_fqdn(h):
                        trusted_hosts.add(h)

    return {
        "probe_allow_methods": sorted(allow_methods),
        "allow_http_modes": sorted(allow_http_modes),
        "probe_param_guards": param_guards,
        "canonical_probe_urls": canonical_urls,
        "trusted_hosts": sorted(trusted_hosts),
        "probe_proxy_mode": proxy_mode,
        "probe_allowed_hosts": sorted(proxy_allowed_hosts),
    }


def _http_request_direct(
    clean_url: str,
    resolved_ip: str,
    http_method: str,
    body_bytes: Optional[bytes],
    headers: Dict[str, str],
    timeout_sec: float,
    max_bytes: int,
) -> Tuple[int, Dict[str, str], bytes]:
    """Execute single non-redirecting HTTP/HTTPS request directly against pre-validated `resolved_ip` (SNI preserved)."""
    sp = urlsplit(clean_url)
    scheme = sp.scheme.lower()
    host = sp.hostname or ""
    port = sp.port or (443 if scheme == "https" else 80)
    path_q = (sp.path or "/") + (f"?{sp.query}" if sp.query else "")

    raw_sock = socket.create_connection((resolved_ip, port), timeout=timeout_sec)
    try:
        if scheme == "https":
            ctx = ssl.create_default_context()
            sock: socket.socket = ctx.wrap_socket(raw_sock, server_hostname=host)
        else:
            sock = raw_sock
        conn = http.client.HTTPConnection(host, port=port, timeout=timeout_sec)
        conn.sock = sock
        req_headers = dict(headers)
        req_headers["Host"] = host if sp.port is None else f"{host}:{sp.port}"
        req_headers["Connection"] = "close"
        conn.request(http_method, path_q, body=body_bytes, headers=req_headers)
        resp = conn.getresponse()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        data = resp.read(max_bytes + 1)[:max_bytes] if http_method != "HEAD" else b""
        status = int(resp.status)
        conn.close()
        return status, resp_headers, data
    finally:
        try:
            raw_sock.close()
        except OSError:
            pass


def _http_request_via_system_proxy(
    clean_url: str,
    proxy_url: str,
    http_method: str,
    body_bytes: Optional[bytes],
    headers: Dict[str, str],
    timeout_sec: float,
    max_bytes: int,
) -> Tuple[int, Dict[str, str], bytes]:
    """Execute single non-redirecting HTTPS CONNECT tunnel request through configured system proxy."""
    sp = urlsplit(clean_url)
    p_sp = urlsplit(proxy_url)
    scheme = sp.scheme.lower()
    host = sp.hostname or ""
    port = sp.port or (443 if scheme == "https" else 80)
    p_host = p_sp.hostname or ""
    p_port = p_sp.port or 8080
    path_q = (sp.path or "/") + (f"?{sp.query}" if sp.query else "")

    if scheme == "https":
        ctx = ssl.create_default_context()
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(p_host, p_port, timeout=timeout_sec, context=ctx)
        conn.set_tunnel(host, port)
    else:
        conn = http.client.HTTPConnection(p_host, p_port, timeout=timeout_sec)
        path_q = clean_url

    try:
        req_headers = dict(headers)
        req_headers["Host"] = host if sp.port is None else f"{host}:{sp.port}"
        req_headers["Connection"] = "close"
        conn.request(http_method, path_q, body=body_bytes, headers=req_headers)
        resp = conn.getresponse()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        data = resp.read(max_bytes + 1)[:max_bytes] if http_method != "HEAD" else b""
        status = int(resp.status)
        return status, resp_headers, data
    finally:
        conn.close()


def execute_probe(
    *,
    mode: str,
    url: str,
    method: str = "",
    params: Any = None,
    policy: Dict[str, object],
    audit_mode: bool = False,
    timeout: float = MAX_TIMEOUT_SEC,
    max_bytes: int = MAX_BYTES_LIMIT,
) -> Dict[str, object]:
    """Execute a single read-only external truth probe with full SSRF, policy, and Mode B trust guards."""
    mode_l = (mode or "").strip().lower()
    eff_timeout = max(0.5, min(float(timeout), MAX_TIMEOUT_SEC))
    eff_max_bytes = max(256, min(int(max_bytes), MAX_BYTES_LIMIT))

    clean_url, host, url_err = sanitize_url(url)
    if url_err or not clean_url or not host:
        return {"ok": False, "status": "INVALID_URL", "verdict": "BLOCKED", "message": url_err or "Invalid URL", "exit_code": 2}

    # Mode authorization checks (0 packets sent on denial)
    if mode_l == "rpc":
        allow_methods = set(str(m) for m in (policy.get("probe_allow_methods") or []))
        if not method or method not in allow_methods:
            return {
                "ok": False,
                "status": "METHOD_NOT_ALLOWED",
                "verdict": "BLOCKED",
                "url": clean_url,
                "method": method,
                "message": f"RPC method '{method}' is not in declarative probe_allow_methods.",
                "exit_code": 2,
            }
        guard_err = check_param_guards(method, params, policy.get("probe_param_guards") or [])  # type: ignore[arg-type]
        if guard_err:
            return {
                "ok": False,
                "status": "PARAM_GUARD_FAILED",
                "verdict": "BLOCKED",
                "url": clean_url,
                "method": method,
                "message": guard_err,
                "exit_code": 2,
            }
    elif mode_l in ("head", "get"):
        allow_http = {str(x).lower() for x in (policy.get("allow_http_modes") or [])}
        if mode_l not in allow_http:
            return {
                "ok": False,
                "status": "HTTP_MODE_NOT_ALLOWED",
                "verdict": "BLOCKED",
                "url": clean_url,
                "mode": mode_l,
                "message": f"HTTP mode '{mode_l}' is not authorized by allow_http_modes ({sorted(allow_http)}).",
                "exit_code": 2,
            }
    else:
        return {"ok": False, "status": "INVALID_MODE", "verdict": "BLOCKED", "message": f"Unsupported mode '{mode}'", "exit_code": 2}

    # Mode B UNTRUSTED_PROBE_URL hard boundary across ALL THREE modes (rpc | get | head) — 0 outbound packets!
    if audit_mode:
        trusted_hosts = {str(h).lower() for h in (policy.get("trusted_hosts") or [])}
        if host not in trusted_hosts:
            return {
                "ok": False,
                "status": "UNTRUSTED_PROBE_URL",
                "verdict": "NEEDS_EVIDENCE",
                "url": clean_url,
                "mode": mode_l,
                "method": method or None,
                "message": (
                    f"Mode B refuses outbound {mode_l.upper()} probe to untrusted PR host '{host}' "
                    "(not in base_sha trusted config or canonical_probe_urls); 0 packets sent."
                ),
                "exit_code": 2,
            }

    # Network routing: direct (SSRF ipaddress guard + pinned IP) vs system_allowlist enterprise proxy
    proxy_mode = str(policy.get("probe_proxy_mode", "direct"))
    proxy_allowed = {str(h).lower() for h in (policy.get("probe_allowed_hosts") or [])}
    sys_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or ""
    use_proxy = bool(proxy_mode == "system_allowlist" and sys_proxy and is_valid_public_fqdn(host) and host in proxy_allowed)

    resolved_ip: Optional[str] = None
    if not use_proxy:
        sp = urlsplit(clean_url)
        port = sp.port or (443 if sp.scheme.lower() == "https" else 80)
        resolved_ip, resolve_err = resolve_and_validate_host(host, port)
        if resolve_err or not resolved_ip:
            is_ssrf = (resolve_err or "").startswith("SSRF_BLOCKED")
            return {
                "ok": False,
                "status": "SSRF_BLOCKED" if is_ssrf else "PROBE_UNAVAILABLE",
                "verdict": "BLOCKED" if is_ssrf else "NEEDS_EVIDENCE",
                "url": clean_url,
                "mode": mode_l,
                "message": resolve_err or "Resolution failed",
                "exit_code": 2 if is_ssrf else 3,
            }

    # Build read-only anonymous request (0 credentials, 0 cookies)
    if mode_l == "rpc":
        http_method = "POST"
        payload_obj: Dict[str, object] = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            payload_obj["params"] = params
        body_bytes: Optional[bytes] = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "code-guard-readonly-probe/1.2"}
    else:
        http_method = "HEAD" if mode_l == "head" else "GET"
        body_bytes = None
        headers = {"Accept": "*/*", "User-Agent": "code-guard-readonly-probe/1.2"}

    t0 = time.monotonic()
    try:
        if use_proxy:
            http_status, resp_headers, data = _http_request_via_system_proxy(
                clean_url, sys_proxy, http_method, body_bytes, headers, eff_timeout, eff_max_bytes
            )
        else:
            http_status, resp_headers, data = _http_request_direct(
                clean_url, resolved_ip or "", http_method, body_bytes, headers, eff_timeout, eff_max_bytes
            )
    except Exception as exc:
        return {
            "ok": False,
            "status": "PROBE_UNAVAILABLE",
            "verdict": "NEEDS_EVIDENCE",
            "url": clean_url,
            "mode": mode_l,
            "method": method or None,
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
            "message": f"Read-only probe could not reach '{host}': {type(exc).__name__}: {exc}",
            "exit_code": 3,
        }

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    if http_status in (401, 403):
        canonical_hint = policy.get("canonical_probe_urls") or {}
        if mode_l == "rpc":
            curl_cmd = (
                f"curl -sS -X POST '{clean_url}' -H 'Content-Type: application/json' "
                f"-H 'Authorization: Bearer <REDACTED_API_KEY>' "
                f"-d '{json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params if params is not None else []})}'"
            )
        else:
            curl_cmd = f"curl -sSI '{clean_url}' -H 'Authorization: Bearer <REDACTED_API_KEY>'"
        return {
            "ok": False,
            "status": "PROBE_AUTH_REQUIRED",
            "verdict": "NEEDS_EVIDENCE",
            "http_status": http_status,
            "url": clean_url,
            "mode": mode_l,
            "method": method or None,
            "elapsed_ms": elapsed_ms,
            "canonical_probe_urls": canonical_hint,
            "manual_verify_cmd": curl_cmd,
            "record_proof_hint": (
                f"python3 scripts/readonly_probe.py --record-manual-proof --repo <repo> "
                f"--endpoint '{clean_url}' --method '{method or mode_l}' --status {http_status} --cmd-excerpt \"{redact_text(curl_cmd)}\""
            ),
            "message": f"Endpoint returned HTTP {http_status}; remains NEEDS_EVIDENCE (never fake-green). Verify locally and record proof.",
            "exit_code": 3,
        }

    if http_status == 429 or http_status >= 500:
        return {
            "ok": False,
            "status": "PROBE_UNAVAILABLE",
            "verdict": "NEEDS_EVIDENCE",
            "http_status": http_status,
            "url": clean_url,
            "mode": mode_l,
            "method": method or None,
            "elapsed_ms": elapsed_ms,
            "message": f"Endpoint returned HTTP {http_status} (0 retry storms); remains NEEDS_EVIDENCE.",
            "exit_code": 3,
        }

    body_preview = data.decode("utf-8", errors="replace")[:512] if data else ""
    parsed_rpc: Optional[Dict[str, object]] = None
    if mode_l == "rpc" and data:
        try:
            obj = json.loads(data.decode("utf-8", errors="replace"))
            if isinstance(obj, dict):
                parsed_rpc = obj
        except json.JSONDecodeError:
            parsed_rpc = None

    return {
        "ok": True,
        "status": "PROBE_OK",
        "verdict": "VERIFIED",
        "http_status": http_status,
        "url": clean_url,
        "mode": mode_l,
        "method": method or None,
        "proxy_used": "system_allowlist" if use_proxy else "direct",
        "elapsed_ms": elapsed_ms,
        "location": resp_headers.get("location"),
        "content_type": resp_headers.get("content-type"),
        "rpc_error": parsed_rpc.get("error") if isinstance(parsed_rpc, dict) else None,
        "body_preview": body_preview,
        "exit_code": 0,
    }


def _resolve_git_dir(repo: Path) -> Optional[Path]:
    rc, out, _ = git_run(repo, "rev-parse", "--git-dir")
    if rc != 0 or not out.strip():
        return None
    p = Path(out.strip())
    return p if p.is_absolute() else (repo / p).resolve()


def record_manual_proof(
    *,
    repo: Path,
    endpoint: str,
    method: str,
    status_code: int,
    cmd_excerpt: str,
    branch: str = "",
    config_hash: str = "",
) -> Dict[str, object]:
    """Record a sanitized, 24h-TTL manual verification proof into `.git/code-guard-probe-cache.json`."""
    git_dir = _resolve_git_dir(repo)
    if git_dir is None:
        return {"ok": False, "status": "INVALID_REPO", "message": f"Not a git repository: {repo}", "exit_code": 2}
    clean_url, _, url_err = sanitize_url(endpoint)
    if url_err or not clean_url:
        return {"ok": False, "status": "INVALID_URL", "message": url_err or "Invalid endpoint", "exit_code": 2}

    eff_branch = branch.strip() or git_current_branch(repo)
    eff_hash = config_hash.strip() or compute_repo_endpoint_config_sha256(repo)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=MANUAL_PROOF_TTL_HOURS)
    record = {
        "branch": eff_branch,
        "normalized_endpoint": clean_url,
        "method": (method or "get").strip(),
        "endpoint_config_sha256": eff_hash,
        "status": int(status_code),
        "cmd_excerpt": redact_text(cmd_excerpt)[:240],
        "recorded_at": now.isoformat(),
        "expires_at": expires.isoformat(),
    }

    cache_path = git_dir / "code-guard-probe-cache.json"
    entries: List[Dict[str, object]] = []
    if cache_path.is_file():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict) and isinstance(loaded.get("proofs"), list):
                entries = [e for e in loaded["proofs"] if isinstance(e, dict)]
        except (OSError, json.JSONDecodeError):
            entries = []

    # Replace matching (branch, normalized_endpoint, method) entry & prune expired
    kept: List[Dict[str, object]] = []
    for e in entries:
        if (
            str(e.get("branch", "")) == eff_branch
            and str(e.get("normalized_endpoint", "")) == clean_url
            and str(e.get("method", "")) == record["method"]
        ):
            continue
        try:
            exp_dt = datetime.fromisoformat(str(e.get("expires_at", "")))
            if exp_dt > now:
                kept.append(e)
        except ValueError:
            continue
    kept.append(record)
    cache_path.write_text(json.dumps({"version": 1, "proofs": kept}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "status": "PROOF_RECORDED",
        "cache_path": str(cache_path),
        "record": record,
        "pr_comment_hint": (
            f"Verified `{record['method']}` against `{clean_url}` (HTTP {status_code}, "
            f"config_sha256={eff_hash[:12]}): `{record['cmd_excerpt']}`"
        ),
        "exit_code": 0,
    }


def load_valid_manual_proofs(repo: Path, *, branch: str = "") -> List[Dict[str, object]]:
    """Read `.git/code-guard-probe-cache.json` in Mode A and return non-expired proofs matching current config hash."""
    git_dir = _resolve_git_dir(repo)
    if git_dir is None:
        return []
    cache_path = git_dir / "code-guard-probe-cache.json"
    if not cache_path.is_file():
        return []
    try:
        loaded = json.loads(cache_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return []
    raw_proofs = loaded.get("proofs") if isinstance(loaded, dict) else None
    if not isinstance(raw_proofs, list):
        return []

    eff_branch = branch.strip() or git_current_branch(repo)
    cur_hash = compute_repo_endpoint_config_sha256(repo)
    now = datetime.now(timezone.utc)
    valid: List[Dict[str, object]] = []
    for item in raw_proofs:
        if not isinstance(item, dict):
            continue
        if str(item.get("branch", "")) != eff_branch:
            continue
        if str(item.get("endpoint_config_sha256", "")) != cur_hash:
            continue
        try:
            exp_dt = datetime.fromisoformat(str(item.get("expires_at", "")))
            if exp_dt <= now:
                continue
        except ValueError:
            continue
        valid.append({
            "branch": eff_branch,
            "normalized_endpoint": str(item.get("normalized_endpoint", "")),
            "method": str(item.get("method", "")),
            "endpoint_config_sha256": cur_hash,
            "status": item.get("status"),
            "cmd_excerpt": str(item.get("cmd_excerpt", "")),
            "recorded_at": str(item.get("recorded_at", "")),
            "expires_at": str(item.get("expires_at", "")),
        })
    return valid


def main() -> None:
    ap = argparse.ArgumentParser(description="Domain-agnostic read-only external truth probe with SSRF guard.")
    ap.add_argument("--mode", choices=["rpc", "head", "get"], default="head", help="Probe mode (rpc|head|get)")
    ap.add_argument("--url", default="", help="Target endpoint URL")
    ap.add_argument("--probe-profile", default="", help="Domain pack profile name (from references/domains/*.md)")
    ap.add_argument("--allow-methods-file", default="", help="Optional JSON policy file")
    ap.add_argument("--repo", default="", help="Target git repository path")
    ap.add_argument("--policy-ref", default="", help="Trusted git ref (base_sha) for loading probe policy")
    ap.add_argument("--audit-mode", action="store_true", help="Mode B strict read-only audit (blocks untrusted URLs)")
    ap.add_argument("--method", default="", help="JSON-RPC method name (for --mode rpc)")
    ap.add_argument("--params", default="", help="JSON-RPC params JSON string (for --mode rpc)")
    ap.add_argument("--timeout", type=float, default=MAX_TIMEOUT_SEC, help="Timeout seconds (clamped <= 5)")
    ap.add_argument("--max-probes", type=int, default=MAX_PROBES_LIMIT, help="Max probe count (clamped <= 5)")
    ap.add_argument("--max-bytes", type=int, default=MAX_BYTES_LIMIT, help="Max response bytes (clamped <= 65536)")
    ap.add_argument("--record-manual-proof", action="store_true", help="Record local 401/403 manual verification proof")
    ap.add_argument("--branch", default="", help="Branch name for --record-manual-proof (default: current branch)")
    ap.add_argument("--endpoint", default="", help="Endpoint URL for --record-manual-proof")
    ap.add_argument("--config-hash", default="", help="Optional explicit endpoint_config_sha256")
    ap.add_argument("--status", type=int, default=200, help="Observed HTTP status code for --record-manual-proof")
    ap.add_argument("--cmd-excerpt", default="", help="Redacted manual verification command excerpt")
    ap.add_argument("--json", action="store_true", help="Output compact JSON")
    args = ap.parse_args()

    repo_path = Path(args.repo).resolve() if args.repo else None
    if args.record_manual_proof:
        if repo_path is None:
            repo_path = Path(".").resolve()
        res = record_manual_proof(
            repo=repo_path,
            endpoint=args.endpoint or args.url,
            method=args.method or args.mode,
            status_code=args.status,
            cmd_excerpt=args.cmd_excerpt,
            branch=args.branch,
            config_hash=args.config_hash,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        sys.exit(int(res.get("exit_code", 0)))  # type: ignore[arg-type]

    if not args.url:
        print(json.dumps({"ok": False, "status": "INVALID_URL", "message": "--url is required"}, ensure_ascii=False))
        sys.exit(2)

    parsed_params: Any = None
    if args.params:
        try:
            parsed_params = json.loads(args.params)
        except json.JSONDecodeError as exc:
            print(json.dumps({"ok": False, "status": "INVALID_PARAMS", "message": str(exc)}, ensure_ascii=False))
            sys.exit(2)

    try:
        policy = load_probe_policy(
            probe_profile=args.probe_profile,
            allow_methods_file=args.allow_methods_file,
            repo=repo_path,
            policy_ref=args.policy_ref or None,
            audit_mode=args.audit_mode,
        )
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "status": "AUDIT_SHA_UNRESOLVED", "message": str(exc)}, ensure_ascii=False))
        sys.exit(2)

    res = execute_probe(
        mode=args.mode,
        url=args.url,
        method=args.method,
        params=parsed_params,
        policy=policy,
        audit_mode=args.audit_mode,
        timeout=args.timeout,
        max_bytes=args.max_bytes,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    sys.exit(int(res.get("exit_code", 0)))  # type: ignore[arg-type]


if __name__ == "__main__":
    main()
