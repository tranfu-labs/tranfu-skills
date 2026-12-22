---
id: PM-054-release-script-staging-stdin-proxy-and-lock
domain: side-effects
severity: P2
scope: stack
stack_tags:
  - node-backend
status: active
cluster: ops-release-scripts
one_liner: "Release scripts break when build-input guards hash git staging state instead of file content, when buffered Enter keys auto-cancel interactive prompts, when prechecks bypass the system proxy and retry 403s, or when a past failed deploy record is treated as an active deploy lock."
file_globs:
  - "scripts/*deploy*"
  - "scripts/*release*"
  - "scripts/*publish*"
diff_patterns:
  - "git\\s+status|readline|stdin|HTTP_PROXY|HTTPS_PROXY|deploy.*lock"
keywords:
  - "release script"
  - "deploy precheck"
  - "git staging"
  - "stdin enter"
  - "readline"
  - "HTTPS proxy"
  - "403 retry"
  - "deploy lock"
  - "image digest"
  - "发布脚本"
l1_check: "Temp-repo stage/unstage guard test, pty pre-buffered Enter test, proxy/403 no-retry test, and live image digest + health lock check"
created_at: "2026-12-22"
---

# PM-054 · Release Script Staging Guard, Buffered Stdin Auto-Cancel, Proxy 403 & Stale Failed-Deploy Lock

- **Severity**: P2 | **Domain**: `side-effects` | **Scope**: `stack` (`node-backend`)
- **Trigger**: `git add` during a build aborts release even though file contents did not change; pressing Enter during build auto-cancels the confirmation prompt instantaneously; release script hits repeated 403 where browser succeeds; or an older failed deploy permanently blocks subsequent prechecks even though the previous healthy image is serving traffic.
- **Root Cause**:
  1. Build-input protection hashes `git status` staging classification instead of actual input file contents + branch/HEAD.
  2. Terminal buffers keystrokes pressed during build, and the prompt treats empty line / EOF as cancel/default without draining stdin.
  3. Browser uses the approved HTTPS proxy while the script connects directly from a blocked egress IP and blindly retries definitive 403s.
  4. Precheck treats the latest deploy record's `FAILED` status as "deploy in progress" without inspecting live running image digest and instance health.
- **Fix Pattern**:
  1. Hash actual build input file paths & contents separately from branch/commit checks (stage/unstage passes; file edits/branch switches still block).
  2. Drain stale stdin before prompting, accept only explicit confirm/cancel tokens, and abort safely on closed stdin (EOF).
  3. Route prechecks through the approved proxy and stop immediately on definitive 403 without retries.
  4. Distinguish active in-flight deploys from terminal failed records; for failed records, verify live running image digest matches the last known-good version and instances are healthy before allowing release.
- **Automated Gate**: Temp-repo stage/unstage test, pseudo-TTY buffered Enter test, 403 fail-fast test, and 4-state deploy-lock matrix test.
