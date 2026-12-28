---
id: PM-20261224-offchain-fetch-manual-redirect-and-image-ssrf
domain: side-effects
severity: P1
scope: universal
stack_tags: []
status: active
cluster: offchain-fetch-redirect-ssrf
one_liner: "Fetching user/issuer-controlled off-chain URLs without redirect:'manual' and credentials:'omit' lets HTTP redirects probe localhost/private targets before response.url checks run, and image URL sanitizers must also block private/IPv6 hosts and user:pass@ credentials."
file_globs:
  - "**/*logo*.ts"
  - "**/*metadata*.ts"
  - "**/*fetch*.ts"
  - "**/*image*.ts"
diff_patterns:
  - "redirect:\\s*['\"]manual|isSafeOffchainFetchUrl|sanitizeImageUrl|fetchOffchain"
keywords:
  - "ssrf"
  - "redirect"
  - "manual"
  - "credentials"
  - "omit"
  - "offchain"
  - "metadata"
  - "image"
  - "sanitizeImageUrl"
l1_check: "partial: run_pr_gate.py:G14_EXTERNAL_FETCH_NO_REDIRECT (redirect/credentials/SSRF warning; 3xx hop & image sanitizer enforced via unit tests & L2)"
created_at: "2026-12-24"
---

# PM-20261224 · Off-Chain Metadata Fetch Manual Redirect Guard and Image URL SSRF Hardening

- **Severity**: P1 | **Domain**: `side-effects` | **Scope**: `universal`
- **Trigger**: Fetching attacker-controlled off-chain metadata URIs (IPFS/Arweave/HTTPS JSON) and rendering direct third-party image URLs in browser UI.
- **Root Cause**:
  1. Calling `fetch(url)` without `redirect: 'manual'` allows the browser/runtime to automatically follow HTTP 301/302/307/308 redirects to `http://127.0.0.1` or private/metadata IPs BEFORE application code inspects `response.url`, violating pre-flight SSRF protection.
  2. Image URL sanitizers that only reject `javascript:`/`data:`/`//evil.com` still accept `http(s)://127.0.0.1`, RFC1918 private hosts, raw IPv6 literals, and `https://user:pass@host` URLs that can probe local services or trigger browser Basic-Auth prompts.
- **Fix Pattern**:
  1. Always call off-chain metadata `fetch` with `{ redirect: 'manual', credentials: 'omit' }`; reject `response.type === 'opaqueredirect'`; for 3xx responses, resolve the `Location` header and validate it with a strict URL/SSRF guard BEFORE issuing the next hop (bounded to max 2 safe hops so legitimate gateway redirects still work while disallowed targets receive 0 requests).
  2. Reject embedded credentials (`parsed.username || parsed.password`) and private/localhost/IPv6 hosts in image URL sanitizers in addition to unsafe schemes.
- **Automated Gate**: `run_pr_gate.py` (`G14_EXTERNAL_FETCH_NO_REDIRECT`) warns on external/dynamic HTTP fetch calls (including `typeof fetch` aliases) lacking `redirect: 'manual'`, `credentials: 'omit'`, or in-scope URL/SSRF validation; pair with unit tests asserting `0` second-hop requests to disallowed redirect targets and private/credential URL rejections.
