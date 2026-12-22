---
id: PM-047-prerender-seo-robots-and-sitemap-cache-drift
domain: i18n-routing
severity: P1
scope: universal
stack_tags: []
status: active
cluster: seo-prerender-cache
one_liner: "Maintaining separate public-route allowlists for sitemaps vs static HTML prerender leaves indexable pages with initial <meta name='robots' content='noindex'>, while CDN sitemap shards can stay stale even when root sitemap index or query-string probes look fresh."
file_globs:
  - "scripts/*sitemap*"
  - "scripts/*seo*"
  - "scripts/*prerender*"
  - "**/robots*"
  - "**/sitemap*"
diff_patterns:
  - "noindex|robots|sitemap"
keywords:
  - "SEO"
  - "noindex"
  - "robots"
  - "sitemap"
  - "prerender"
  - "static HTML"
  - "CDN cache"
  - "sitemap shard"
  - "站点地图"
  - "禁止收录"
l1_check: "Post-build HTML test asserting every public route has exactly 1 indexable robots tag (and private/error pages keep noindex) + parameterless shard verification"
created_at: "2026-12-22"
---

# PM-047 · Prerender Initial HTML `noindex` Drift & Stale CDN Sitemap Shards

- **Severity**: P1 | **Domain**: `i18n-routing` | **Scope**: `universal`
- **Trigger**: Public landing pages appear in `sitemap.xml` and look indexable after client JS executes, yet initial build HTML still ships `<meta name="robots" content="noindex">`; or after deploy, root `sitemap.xml` and `shard.xml?v=1` show new URLs while crawler requests to parameterless `shard.xml` still hit stale CDN cache.
- **Root Cause**:
  1. Sitemap generator and static HTML prerenderer maintain separate allowlists; post-JS DOM inspection masks raw HTML tags that crawlers read first.
  2. Root sitemap index and individual shards are cached under independent CDN cache keys, and probing with `?query` bypasses the real parameterless cache entry.
- **Fix Pattern**:
  1. Derive sitemap entries and initial HTML `robots` meta from one shared public-route / non-public-exclusion source of truth.
  2. Assert directly against raw built HTML files (not only post-hydration DOM) that each page has exactly one `robots` tag (indexable for public pages; `noindex` for account/internal/404 pages).
  3. Purge affected sitemap shards alongside the root index and verify target URLs on parameterless shard URLs checking `Age` / cache status.
- **Automated Gate**: Post-build script parsing raw `dist/**/*.html` to verify single `robots` meta parity with `sitemap*.xml`.
