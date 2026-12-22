---
id: PM-022-macos-case-insensitive-file-overwrite
domain: testing
severity: P1
severity_calibrated: true
scope: universal
stack_tags: []
status: active
cluster: fs-case-collision
one_liner: "On macOS case-insensitive APFS, creating a new module whose lowercase name collides with an existing sibling file silently overwrites the existing file on disk and breaks unrelated consumers; check directory listing before creating files and diff the full test suite."
file_globs: []
diff_patterns: []
keywords:
  - "macos"
  - "case-insensitive"
  - "APFS"
  - "overwrite"
  - "leaf module"
  - "circular dependency"
l1_check: "diff_full_tests.py + production build"
created_at: "2026-12-21"
---

# PM-022 · macOS Case-Insensitive Filesystem Silent File Overwrite When Extracting Modules

- **Severity**: P0 | **Domain**: `testing` | **Origin**: Frontend Module Extraction Refactor (`src/request/dataAssets.ts` extraction to break circular dependency)
- **Trigger**: Creating a new module `src/request/apiClient.ts` on macOS (default case-insensitive APFS) in a directory that already contains `src/request/ApiClient.ts` (or a differently cased sibling).
- **Root Cause**: On macOS case-insensitive filesystems, writing `src/request/apiClient.ts` does not fail with `EEXIST` and instead **silently overwrites** the existing `src/request/ApiClient.ts` in place, wiping exported API helpers used by unrelated pages. Running only hand-picked unit tests for the new file hides the breakage until a full test suite diff or production TypeScript build runs.
- **Fix Pattern**:
  1. Before creating ANY new file, run `ls` (or case-insensitive `find`/`git ls-files`) on the target directory to verify no case-colliding filename exists (e.g., name the leaf module `apiClientAssets.ts` instead of `apiClient.ts`).
  2. When **fixing** an existing case-collision tracked in Git (two index entries differing only by case), deleting only the duplicate index entry causes fast-forward `git pull` on existing macOS checkouts to delete the shared on-disk file without rewriting the retained path (since its blob did not change). In the same fix commit, delete the duplicate index entry AND make a real content update to the retained file (verified on old checkouts of both spellings + clean clone).
  3. Always run `git status` + `diff_full_tests.py` (full test suite diff vs `origin/main`, `PM-012`) and a full production build (`tsc --noEmit`) before accepting a refactor round.
- **Automated Gate**: `diff_full_tests.py` (`new_failures == []`) + full production build type-check + pre-create directory listing check.
