---
id: PM-014-cdn-404-immutable-cache-poisoning
domain: build-cache-assets
severity: P0
scope: universal
stack_tags: []
status: active
cluster: cdn-cache-poisoning
one_liner: "CDN/Cloudflare Cache Rules with edge_ttl override_origin (missing status_code_ttl) or Response Header immutable rules without http.response.code==200 permanently poison-cache transient deploy-cutover 404s for 1 year."
file_globs:
  - "public/_headers"
  - "_headers"
  - "vercel.json"
  - "netlify.toml"
  - "scripts/*cf*"
diff_patterns:
  - "override_origin"
  - "status_code_ttl"
  - "immutable"
  - "Cache-Control"
keywords:
  - "cloudflare"
  - "CDN"
  - "immutable"
  - "cache poisoning"
  - "status_code_ttl"
  - "ChunkLoadError"
  - "发版打不开"
l1_check: "Live double-HEAD probe on nonexistent chunk asserting 404 + no-store + cf-cache-status != HIT"
created_at: "2026-12-21"
---

# PM-014 · CDN/Cloudflare 404 Edge & `immutable` Cache Poisoning on Async-Chunk Deploy

- **Severity**: P0 | **Domain**: `build-cache-assets` | **Origin**: Production outage immediately after rolling out async-chunk boot + parallel prefetch on Cloudflare Pages
- **Trigger**: Deploying a build that fetches multiple newly-hashed async chunks (`main.<hash>.js` -> parallel `*.chunk.js`) behind a CDN where `/static/*` Cache Rules use `edge_ttl.mode = override_origin` without `status_code_ttl` and Response Header Transform Rules set `Cache-Control: public, max-age=31536000, immutable` without checking `http.response.code eq 200`.
- **Root Cause**: During the 1–15s edge propagation window of a Pages/CDN deploy, a subset of parallel chunk requests can transiently hit a lagging origin replica and receive `404 text/html`. Without status-code scoping (`status_code_ttl` + `http.response.code eq 200`), both Cloudflare Edge (`cf-cache-status: HIT`) and the browser (`immutable, max-age=31536000`) permanently cache that `404` HTML for 1 year, causing total site failure (`Failed to load application resources` / strict MIME type mismatch) that survives every manual reload until full-zone cache purge.
- **Fix Pattern**:
  1. In CDN Cache Rules (`http_request_cache_settings`), ALWAYS set `status_code_ttl` so `200-299` gets long TTL and `300-599` gets `value: 0` (Do not cache), and set `browser_ttl.mode = respect_origin`.
  2. In Response Header Transform Rules (`http_response_headers_transform`), gate `Cache-Control: public, max-age=31536000, immutable` strictly on `http.response.code eq 200`, and add an explicit rule setting `Cache-Control: no-store, max-age=0` whenever `http.response.code ge 400` on static paths/extensions.
  3. After fixing rules, purge poisoned cache entries before re-deploying.
- **Automated Gate**: Pre-release live `curl -sI` probe against a random non-existent `/static/js/probe-<ts>.chunk.js` TWICE: assert `HTTP 404`, `cache-control` contains `no-store` (NEVER `immutable`), and 2nd request `cf-cache-status` is NEVER `HIT`.
