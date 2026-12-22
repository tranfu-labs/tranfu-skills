---
id: PM-051-oauth-challenge-race-and-proxy-rate-limit
domain: side-effects
severity: P0
scope: stack
stack_tags:
  - node-backend
status: active
cluster: auth-proxy-security
one_liner: "Pop-then-verify OAuth challenges lets stale callbacks delete newer logins; trusting proxy upstream IP in login rate-limiters locks out innocent users behind the same proxy; and hardcoded endpoints/health network names mask real connections or server-side CORS 403s."
file_globs:
  - "**/*oauth*"
  - "**/*auth*"
  - "**/*login*"
  - "**/*proxy*"
  - "**/*health*"
  - "**/*nginx*"
diff_patterns:
  - "x-forwarded-for|trust proxy|oauth.*state|challenge|healthz|/health"
keywords:
  - "OAuth"
  - "challenge race"
  - "one-time token"
  - "reverse proxy"
  - "X-Forwarded-For"
  - "rate limit lockout"
  - "health check"
  - "hardcoded endpoint"
  - "CORS 403"
  - "OPTIONS preflight"
l1_check: "Auth tests for stale OAuth callback vs new login, multi-client behind shared proxy + spoofed X-Forwarded-For, and dynamic health-check network probe"
created_at: "2026-12-22"
---

# PM-051 · OAuth Challenge Race, Shared-Proxy Rate-Limit Lockout & Misleading Env/CORS Diagnostics

- **Severity**: P0 | **Domain**: `side-effects` | **Scope**: `stack` (`node-backend`)
- **Trigger**: Re-starting OAuth in a second tab causes the old tab's late callback to delete the new tab's one-time challenge (returning 401 on the valid login); one user's wrong password behind a reverse proxy triggers rate-limit bans for all other users; changing env vars leaves a component or `/health` endpoint reporting a hardcoded network; or browser CORS failure hides a server 403 / redirect on `OPTIONS`.
- **Root Cause**:
  1. Server deletes/pops the active challenge before checking whether the callback's login ID matches.
  2. Reverse proxy forwards the proxy hop IP (or accepts untrusted `X-Forwarded-For`), collapsing all users into one rate-limit key.
  3. Components/health checks reference hardcoded global clients or static network labels instead of injected live connections; CORS errors are misattributed to flaky frontend networks.
- **Fix Pattern**:
  1. Bind a unique login ID and match + consume the challenge in a single atomic operation so mismatched/expired callbacks never mutate the active challenge.
  2. Trust only explicitly configured proxy hops, overwrite untrusted forwarding headers at the ingress, and reject unverified origins without incrementing auth-failure counters.
  3. Resolve config from one precedence entrypoint, inject live connections, read real network identity in `/health` (returning `unknown` on failure), and inspect `OPTIONS` status/headers/redirects before retrying.
- **Automated Gate**: Tests for old-callback/new-callback/replay OAuth sequence, two clients behind one proxy + spoofed header, and mocked network-switch health checks.
