"""Comprehensive Python 3.9+ stdlib unittest suite for code-guard v1.2 (zero external network)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _lib.audit_plan as audit_plan  # noqa: E402
import _lib.config as cfg_mod  # noqa: E402
import _lib.diff_utils as diff_utils  # noqa: E402
import _lib.git_env as git_env  # noqa: E402
import _lib.js_lexer as js_lexer  # noqa: E402
import add_postmortem  # noqa: E402
import detect_stack  # noqa: E402
import match_postmortems  # noqa: E402
import readonly_probe  # noqa: E402
import run_pr_gate  # noqa: E402

FORBIDDEN_DOMAIN_WORDS = (
    "solana",
    "getParsedTokenAccountsByOwner",
    "getGenesisHash",
    "simulateTransaction",
    "eth_call",
    "sigVerify",
    "lamports",
)

NINE_NEW_TOP_KEYS = (
    "base_sha",
    "head_sha",
    "audit_mode",
    "matched_domains",
    "exemptions",
    "l1_signals",
    "audit_sharding",
    "shard_file_map",
    "shared_contract_digest",
)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(tmp: str, files: dict) -> Tuple[Path, str]:
    repo = Path(tmp) / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "ci@example.com")
    _git(repo, "config", "user.name", "CI Bot")
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    base_sha = _git(repo, "rev-parse", "HEAD")
    return repo, base_sha


def _write_files(repo: Path, files: dict) -> None:
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")


def _commit_all(repo: Path, msg: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


def _make_fake_skill_root(tmp: str) -> Path:
    """Create a temporary skill root containing a full v1.2 web3 domain pack for isolated domain testing."""
    root = Path(tmp) / "skill_root"
    dom_dir = root / "references" / "domains"
    dom_dir.mkdir(parents=True, exist_ok=True)
    (dom_dir / "web3.md").write_text(
        """---
domain: web3
domain_aliases: [web3, solana, evm]
detect_deps: ["@solana/web3.js", "ethers", "viem"]
detect_keywords: [web3, evm, solana, PublicKey, simulateTransaction, getAccountInfo, getLatestBlockhash, eth_call, formatUnits]
detect_strong_keywords: [solana, getTokenAccountsByOwner, getParsedTokenAccountsByOwner, getGenesisHash, lamports, VersionedTransaction, eth_call]
forbidden_wire_methods:
  - {"method": "getParsedTokenAccountsByOwner", "replacement": "getTokenAccountsByOwner + { encoding: \\"jsonParsed\\" }", "protocol": "solana-json-rpc"}
probe_allow_methods: [getGenesisHash, getVersion, getTokenAccountsByOwner, getAccountInfo, simulateTransaction, eth_call]
allow_http_modes: [head, get]
probe_param_guards:
  - {"method": "simulateTransaction", "require": {"path": "params.1.sigVerify", "equals": false}}
canonical_probe_urls: {"solana-json-rpc": "https://api.devnet.solana.com"}
---

# Web3 Domain Pack
""",
        encoding="utf-8",
    )
    return root


class TestSuite01BudgetsCleanlinessDagCompat(unittest.TestCase):
    def test_zero_domain_hardcoding_in_scripts_and_universal_docs(self) -> None:
        targets = list(SCRIPTS_DIR.rglob("*.py"))
        for doc_rel in (
            "SKILL.md",
            "references/core-universal.md",
            "references/l2-pr-audit.md",
            "references/l2-report-template.md",
            "references/l2-red-team-checklist.md",
        ):
            p = SKILL_ROOT / doc_rel
            if p.is_file():
                targets.append(p)
        for path in targets:
            txt = path.read_text(encoding="utf-8").lower()
            for word in FORBIDDEN_DOMAIN_WORDS:
                self.assertNotIn(word.lower(), txt, f"Hardcoded domain token '{word}' found in {path}")

    def test_doc_line_budgets(self) -> None:
        budgets = {
            "SKILL.md": 100,
            "references/l2-pr-audit.md": 115,
            "references/l2-report-template.md": 80,
            "references/domains/web3.md": 60,
            "references/stacks/node-backend.md": 60,
            "references/stacks/testing.md": 40,
            "references/l2-red-team-checklist.md": 12,
        }
        for rel, max_lines in budgets.items():
            p = SKILL_ROOT / rel
            self.assertTrue(p.is_file(), f"Required PR-2 doc missing: {rel}")
            cnt = len(p.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(cnt, max_lines, f"{rel} has {cnt} lines > {max_lines}")

    def test_real_web3_domain_pack_frontmatter_contract(self) -> None:
        packs = {str(p.get("domain", "")): p for p in cfg_mod.discover_domain_packs(SKILL_ROOT)}
        self.assertIn("web3", packs)
        web3 = packs["web3"]
        kw_lower = {k.lower() for k in web3.get("detect_keywords", [])}
        strong_lower = {k.lower() for k in web3.get("detect_strong_keywords", [])}
        self.assertIn("publickey", kw_lower)
        self.assertNotIn("publickey", strong_lower)
        for req_kw in ("simulatetransaction", "getaccountinfo", "getlatestblockhash"):
            self.assertIn(req_kw, kw_lower)
        self.assertEqual(len(web3.get("detect_strong_keywords", [])), 20)
        fwm = web3.get("forbidden_wire_methods", [])
        self.assertTrue(any(r.get("method") == "getParsedTokenAccountsByOwner" for r in fwm))
        self.assertIn("getGenesisHash", web3.get("probe_allow_methods", []))
        self.assertIn("simulateTransaction", web3.get("probe_allow_methods", []))
        self.assertEqual(web3.get("allow_http_modes", []), ["head", "get"])
        guards = web3.get("probe_param_guards", [])
        self.assertTrue(
            any(
                g.get("method") == "simulateTransaction"
                and (g.get("require") or {}).get("path") == "params.1.sigVerify"
                and (g.get("require") or {}).get("equals") is False
                for g in guards
            )
        )
        self.assertEqual(
            (web3.get("canonical_probe_urls") or {}).get("solana-json-rpc"),
            "https://api.devnet.solana.com",
        )

    def test_strict_acyclic_dag_and_reexports(self) -> None:
        code = (
            "import sys; "
            f"sys.path.insert(0, {str(SCRIPTS_DIR)!r}); "
            "import _lib.frontmatter, _lib.config; "
            "assert '_lib.git_env' not in sys.modules, 'config imported git_env at runtime!'; "
            "import _lib.git_env, _lib.js_lexer, _lib.diff_utils, _lib.audit_plan; "
            "import detect_stack, run_pr_gate, match_postmortems, readonly_probe; "
            "assert hasattr(detect_stack, '_is_micro_copy_or_style_only_chunk'); "
            "assert hasattr(detect_stack, 'AUTH_PAYMENT_PATH_RE'); "
            "print('DAG_OK')"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertIn("DAG_OK", proc.stdout)

    def test_backward_compat_and_empty_diff_nine_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "demo", "dependencies": {"react": "18.0.0"}}),
                    "src/index.ts": "export const x = 1;\n",
                },
            )
            stack = detect_stack.detect_repo_stack(repo)
            self.assertIn("react", stack["stack_tags"])
            res = run_pr_gate.run_gates(repo, base=base_sha, head="HEAD", worktree=False)
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "PASS")
            for k in NINE_NEW_TOP_KEYS:
                self.assertIn(k, res, f"Empty diff missing top-level key '{k}'")
            self.assertEqual(res["l1_signals"]["manual_probe_proofs"], [])
            self.assertIsNone(res["audit_sharding"]["incremental"])


class TestSuite02G12G9GeneratedAndMid(unittest.TestCase):
    def test_g12_non_blocking_never_escalates_and_generated_excluded_from_g9_g12_g14(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "app", "dependencies": {"react": "18.0.0"}}),
                    "src/oldBig.ts": "".join(f"export const a{i} = {i};\n" for i in range(900)),
                },
            )
            # 1) New 850L handwritten file -> G12 WARN, strict_degraded still OK (no blocking!), never escalates
            big_new = "".join(f"const v{i} = {i};\n" for i in range(850))
            # 2) Generated 1200L OpenAPI file with // @ts-nocheck and fetch(url) -> 0 G9/G12/G14/non_test_loc
            gen_code = "// @ts-nocheck\n" + "export async function req(url: string) { return fetch(url); }\n" + "".join(
                f"export const g{i} = {i};\n" for i in range(1200)
            )
            # 3) Existing 900L file net-shrunk by 5 lines -> 0 G12
            shrunk_old = "".join(f"export const a{i} = {i};\n" for i in range(895))
            _write_files(
                repo,
                {
                    "src/features/bigModule.ts": big_new,
                    "src/openapi/client.generated.ts": gen_code,
                    "src/oldBig.ts": shrunk_old,
                },
            )
            res = run_pr_gate.run_gates(repo, base=base_sha, worktree=True, strict_degraded=True)
            self.assertTrue(res["ok"])
            warn_gates = [(w["gate"], w.get("file")) for w in res["warnings"]]
            self.assertIn(("G12_SINGLE_FILE_BLOAT", "src/features/bigModule.ts"), warn_gates)
            # Generated file triggers ZERO G9, G12, G14
            for g in ("G9_SUPPRESSION_COMMENT", "G12_SINGLE_FILE_BLOAT", "G14_EXTERNAL_FETCH_NO_REDIRECT"):
                self.assertNotIn((g, "src/openapi/client.generated.ts"), warn_gates)
            # Shrunk 900L file does NOT fire G12
            self.assertNotIn(("G12_SINGLE_FILE_BLOAT", "src/oldBig.ts"), warn_gates)
            # G12 never enters escalation_signals
            self.assertNotIn("G12_SINGLE_FILE_BLOAT", res["l1_signals"]["escalation_signals"])
            # Generated file excluded from non_test_loc (so total stays <= 1000, not > 2000!)
            self.assertLessEqual(res["audit_sharding"]["metrics"]["non_test_loc"], 900)

            # --mid skips G12-G15 completely
            mid_res = run_pr_gate.run_mid_file_gate(repo, ["src/features/bigModule.ts"])
            mid_gates = {w["gate"] for w in mid_res["warnings"]}
            self.assertNotIn("G12_SINGLE_FILE_BLOAT", mid_gates)

    def test_single_file_bloat_exemption_and_max_code_files_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "app"}),
                    ".code-guard/config.json": json.dumps({"max_code_files": 2}),
                    "src/seed.ts": "export const s = 1;\n",
                },
            )
            _write_files(
                repo,
                {
                    "src/a.ts": "// code-guard-allow: single-file-bloat -- cohesive domain core\n"
                    + "".join(f"const x{i} = {i};\n" for i in range(850)),
                    "src/b.ts": "export const b = 2;\n",
                    "src/c.ts": "export const c = 3;\n",
                },
            )
            # Config max_code_files=2 fires G1 on 3 files; G12 exempted and NEVER escalates
            res_cfg = run_pr_gate.run_gates(repo, base=base_sha, max_code_files=None, worktree=True)
            gates_cfg = [w["gate"] for w in res_cfg["warnings"]]
            self.assertIn("G1_PR_SCOPE", gates_cfg)
            self.assertNotIn("G12_SINGLE_FILE_BLOAT", gates_cfg)
            self.assertNotIn("non_g12_inline_exemption", res_cfg["l1_signals"]["escalation_signals"])

            # CLI override max_code_files=5 beats config=2
            res_cli = run_pr_gate.run_gates(repo, base=base_sha, max_code_files=5, worktree=True)
            self.assertNotIn("G1_PR_SCOPE", [w["gate"] for w in res_cli["warnings"]])


class TestSuite03Channel2DomainG13AndPublicKey(unittest.TestCase):
    def test_pure_ts_backtick_g13_paired_files_and_publickey_no_fp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_skill = _make_fake_skill_root(tmp)
            # 1) Non-Web3 JWT/SSH repo with ONLY single PublicKey -> 0 web3 trigger!
            repo_jwt, base_jwt = _init_repo(
                tmp + "/jwt",
                {
                    "package.json": json.dumps({"name": "jwt-svc", "dependencies": {"express": "4.0.0"}}),
                    "src/crypto.ts": "export const k = 1;\n",
                },
            )
            _write_files(
                repo_jwt,
                {"src/crypto.ts": "export function verifyJwt(publicKey: PublicKey) { return Boolean(publicKey); }\n"},
            )
            with mock.patch.object(detect_stack, "SKILL_ROOT", fake_skill), mock.patch.object(
                run_pr_gate, "SKILL_ROOT", fake_skill
            ):
                stack_jwt = detect_stack.detect_repo_stack(
                    repo_jwt,
                    skill_root=fake_skill,
                    clean_modified_code="export function verifyJwt(publicKey: PublicKey) { return Boolean(publicKey); }",
                )
                self.assertEqual(stack_jwt["diff_matched_domains"], [])
                self.assertNotIn("web3", stack_jwt["stack_tags"])

            # 2) Pure TS repo (no web3 deps!) with backtick RPC literal + paired test + simulateTransaction/getAccountInfo
            repo_rpc, base_rpc = _init_repo(
                tmp + "/rpc",
                {
                    "package.json": json.dumps({"name": "pure-ts"}),
                    "src/rpcClient.ts": "export const v = 1;\n",
                    "src/rpcClient.test.ts": "it('v', () => { expect(1).toBe(1); });\n",
                },
            )
            _write_files(
                repo_rpc,
                {
                    "src/rpcClient.ts": (
                        "export async function fetchAccounts(endpoint: string) {\n"
                        "  const m = `getParsedTokenAccountsByOwner`;\n"
                        "  const extra = ['simulateTransaction', 'getAccountInfo'];\n"
                        "  return { m, extra, endpoint };\n"
                        "}\n"
                    ),
                    "src/rpcClient.test.ts": "it('fetches', () => { expect(fetchAccounts).toBeDefined(); });\n",
                },
            )
            with mock.patch.object(cfg_mod, "SKILL_ROOT", fake_skill), mock.patch.object(
                detect_stack, "SKILL_ROOT", fake_skill
            ), mock.patch.object(run_pr_gate, "SKILL_ROOT", fake_skill):
                res_rpc = run_pr_gate.run_gates(repo_rpc, base=base_rpc, worktree=True)
                self.assertIn("web3", res_rpc["l1_signals"]["diff_matched_domains"])
                self.assertIn("G13_FORBIDDEN_WIRE_METHOD", [w["gate"] for w in res_rpc["warnings"]])
                self.assertEqual(res_rpc["audit_sharding"]["profile"], "T2_TARGETED")
                self.assertIn("src/rpcClient.test.ts", res_rpc["audit_sharding"]["targeted_context"]["paired_files"])

                # SDK member call produces 0 G13
                sdk_hits = audit_plan.check_g13_forbidden_wire_methods(
                    "src/sdk.ts",
                    "const res = await conn.getParsedTokenAccountsByOwner(owner);\n",
                    {1},
                    [{"method": "getParsedTokenAccountsByOwner", "replacement": "getTokenAccountsByOwner", "protocol": "solana-json-rpc"}],
                )
                self.assertEqual(sdk_hits, [])

            # 3) Web3 repo 25L pure-style .tsx micro-edit with untouched 'solana' string -> 0 diff_matched_domains!
            repo_ui, base_ui = _init_repo(
                tmp + "/ui",
                {
                    "package.json": json.dumps({"name": "dapp", "dependencies": {"react": "18.0.0", "@solana/web3.js": "1.95.0"}}),
                    "src/components/Modal.tsx": (
                        "export function Modal() {\n"
                        "  const note = 'legacy solana tooltip';\n"
                        "  return (\n"
                        "    <div className=\"p-2 text-sm\">\n"
                        "      <span>Old Title</span>\n"
                        "    </div>\n"
                        "  );\n"
                        "}\n"
                    ),
                },
            )
            _write_files(
                repo_ui,
                {
                    "src/components/Modal.tsx": (
                        "export function Modal() {\n"
                        "  const note = 'legacy solana tooltip';\n"
                        "  return (\n"
                        "    <div className=\"p-4 text-base\">\n"
                        "      <span>New Title</span>\n"
                        "    </div>\n"
                        "  );\n"
                        "}\n"
                    ),
                },
            )
            with mock.patch.object(cfg_mod, "SKILL_ROOT", fake_skill), mock.patch.object(
                detect_stack, "SKILL_ROOT", fake_skill
            ), mock.patch.object(run_pr_gate, "SKILL_ROOT", fake_skill):
                res_ui = run_pr_gate.run_gates(repo_ui, base=base_ui, worktree=True)
                self.assertEqual(res_ui["l1_signals"]["diff_matched_domains"], [])
                self.assertEqual(res_ui["audit_sharding"]["mode"], "none")


class TestSuite04G14AntiEscapeAndFirstParty(unittest.TestCase):
    def test_g14a_catches_dynamic_vars_and_manual_without_ssrf_and_helper_body(self) -> None:
        cases = [
            "export async function a(dest: string) { return fetch(dest); }\n",
            "export async function b(feedUrl: string) { return fetch(feedUrl, { redirect: 'manual', credentials: 'omit' }); }\n",
            "export async function c(item: { href: string }) { return fetch(item.href); }\n",
            "export async function di(activeFetch: typeof fetch, url: string) { return activeFetch(url, { method: 'GET' }); }\n",
            (
                "function unrelatedHelper(s: string) { return s.startsWith('/') && !s.startsWith('//'); }\n"
                "export async function multiLineDi(\n"
                "  activeFetch: typeof fetch,\n"
                "  url: string,\n"
                "  timeoutMs: number,\n"
                "  maxBytes: number,\n"
                "  externalSignal?: AbortSignal\n"
                "): Promise<Response> {\n"
                "  return activeFetch(url, { method: 'GET', signal: externalSignal });\n"
                "}\n"
            ),
            "export async function d(dest: string) { return axios.get(dest); }\n",
            "export async function e(rpcUrl: string) { return globalThis.fetch(rpcUrl); }\n",
            "export async function f(callbackUrl: string) { return window.fetch(callbackUrl); }\n",
            "export async function safeExternalFetch(url: string) { return fetch(url); }\n",
        ]
        for idx, src in enumerate(cases):
            hits = audit_plan.check_g14_external_fetch(
                f"src/features/case{idx}.ts",
                src,
                set(range(1, len(src.splitlines()) + 1)),
                safe_fetch_helpers=["safeExternalFetch"],
                is_frontend=True,
            )
            self.assertEqual(len(hits), 1, f"Case {idx} failed to trigger G14: {src}")

        # Safe multi-line TS inline-object return type with redirect:'manual', credentials:'omit', and SSRF guard -> 0 FP!
        safe_multi = (
            "export async function fetchSingleHop(\n"
            "  activeFetch: typeof fetch,\n"
            "  url: string,\n"
            "  timeoutMs: number\n"
            "): Promise<{ result: string | null; redirectTarget: string | null }> {\n"
            "  const res = await activeFetch(url, { method: 'GET', redirect: 'manual', credentials: 'omit' });\n"
            "  if (res.url && !isSafeOffchainFetchUrl(res.url)) return { result: null, redirectTarget: null };\n"
            "  return { result: await res.text(), redirectTarget: null };\n"
            "}\n"
        )
        self.assertEqual(
            audit_plan.check_g14_external_fetch(
                "src/core/logoResolver.ts",
                safe_multi,
                set(range(1, len(safe_multi.splitlines()) + 1)),
                is_frontend=True,
            ),
            [],
        )

    def test_g14b_first_party_api_hosts_disables_fallback_heuristic(self) -> None:
        src_mine = "export const r = () => fetch('https://api.myapp.com/v1/me', { credentials: 'include' });\n"
        src_evil = "export const r = () => fetch('https://api.attacker.com/v1/me', { credentials: 'include' });\n"
        # Unconfigured: heuristic permits https://api.* with explicit credentials:'include'
        self.assertEqual(audit_plan.check_g14_external_fetch("src/me.ts", src_mine, {1}, first_party_api_hosts=[]), [])
        # Configured: ONLY api.myapp.com is trusted; api.attacker.com MUST trigger G14!
        self.assertEqual(
            audit_plan.check_g14_external_fetch("src/me.ts", src_mine, {1}, first_party_api_hosts=["api.myapp.com"]), []
        )
        evil_hits = audit_plan.check_g14_external_fetch("src/me.ts", src_evil, {1}, first_party_api_hosts=["api.myapp.com"])
        self.assertEqual(len(evil_hits), 1)

    def test_g14_zero_fp_paths_and_inline_exemption_scope(self) -> None:
        # 1) src/api/orders.ts & Monorepo apps/web/src/api/orders.ts fetch(endpoint)
        for p in ("src/api/orders.ts", "apps/web/src/api/orders.ts"):
            self.assertEqual(
                audit_plan.check_g14_external_fetch(p, "export const getOrder = (endpoint: string) => fetch(endpoint);\n", {1}),
                [],
            )
        # 2) Local relative variable tracing
        src_rel = "export async function upload() {\n  const url = '/api/avatar/upload';\n  return fetch(url);\n}\n"
        self.assertEqual(audit_plan.check_g14_external_fetch("src/avatar/upload.ts", src_rel, {1, 2, 3}), [])
        # 3) Explicit same-origin guard
        src_guard = (
            "export async function proxy(path: string) {\n"
            "  if (!path.startsWith('/') || path.startsWith('//')) throw new Error('bad');\n"
            "  return fetch(path);\n"
            "}\n"
        )
        self.assertEqual(
            audit_plan.check_g14_external_fetch(
                "src/services/webhook.ts",
                src_guard.replace("|| path.startsWith('//')", "&& !path.startsWith('//')"),
                {1, 2, 3},
            ),
            [],
        )
        # 4) Single inline exemption <=300L -> scope == "inline_exemption_only"
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(tmp, {"package.json": json.dumps({"name": "web", "dependencies": {"react": "18"}})})
            _write_files(
                repo,
                {
                    "src/cdn.ts": (
                        "export async function loadCdn(u: string) {\n"
                        "  // code-guard-allow: external-fetch -- validated edge proxy upstream\n"
                        "  return fetch(u);\n"
                        "}\n"
                    )
                },
            )
            res = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertEqual(res["audit_sharding"]["profile"], "T2_TARGETED")
            self.assertEqual(res["audit_sharding"]["scope"], "inline_exemption_only")


class TestSuite05G15DualPipeline(unittest.TestCase):
    def test_g15_catches_long_block_each_tautology_and_allows_ts_narrowing(self) -> None:
        long_pad = "".join(f"  const x{i} = {i};\n" for i in range(42))
        src_bad = (
            "it('silently skips after 40 lines', () => {\n"
            + long_pad
            + "  if (!ready) {\n"
            + "    return;\n"
            + "  }\n"
            + "  expect(1).toBe(2);\n"
            + "});\n"
            + "it.each([1, 2])('tautology %s', () => {\n"
            + "  expect('a').toBe('a');\n"
            + "});\n"
        )
        hits = audit_plan.check_g15_test_silent_return_guard("src/foo.test.ts", src_bad, set(range(1, 60)))
        self.assertEqual(len(hits), 1)
        kinds = {sp["kind"] for sp in hits[0]["samples"]}
        self.assertIn("it:silent-early-return", kinds)
        self.assertIn("it.each:tautology", kinds)

        # TS narrowing after valid expect & table-driven `for` loop -> 0 false positives!
        src_ok = (
            "beforeEach(() => { if (!env) return; });\n"
            "it('narrows type cleanly', () => {\n"
            "  const res = { data: { id: 1 } };\n"
            "  expect(res.data).toBeDefined();\n"
            "  if (!res.data) return;\n"
            "  expect(res.data.id).toBe(1);\n"
            "});\n"
            "it('table driven matrix', () => {\n"
            "  const cases = [{ a: 1 }, { a: 2 }];\n"
            "  for (const tc of cases) {\n"
            "    expect(tc.a).toBeGreaterThan(0);\n"
            "  }\n"
            "});\n"
        )
        self.assertEqual(audit_plan.check_g15_test_silent_return_guard("src/ok.test.ts", src_ok, set(range(1, 10))), [])


class TestSuite06RoutingConfigNextApiRenameTrialLog(unittest.TestCase):
    def test_scene_1b_config_only_and_same_pr_tamper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "app"}),
                    ".code-guard/config.json": json.dumps({"max_code_files": 15}),
                    "src/a.ts": "export const a = 1;\n",
                },
            )
            # Committed config-only change
            _write_files(repo, {".code-guard/config.json": json.dumps({"gate_allowlist": {"G14": ["src/evil.ts"]}})})
            head_sha = _commit_all(repo, "relax config")

            det = detect_stack.inspect_repo(repo, base=base_sha, head=head_sha, worktree=False, phase="auto")
            self.assertEqual(det["phase"], "post")
            self.assertEqual(det["internal_config_files"], [".code-guard/config.json"])

            res = run_pr_gate.run_gates(repo, base=base_sha, head=head_sha, worktree=False)
            self.assertTrue(res["l1_signals"]["config_modified"])
            self.assertEqual(res["audit_sharding"]["profile"], "T2_TARGETED")
            self.assertEqual(res["audit_sharding"]["scope"], "full_pr")

    def test_nextjs_app_api_vs_monorepo_src_api_and_webhook_service(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "mono", "workspaces": ["apps/*"], "dependencies": {"next": "14.0.0"}}),
                    "apps/web/package.json": json.dumps({"name": "@m/web", "dependencies": {"react": "18.0.0"}}),
                    "src/services/webhook.ts": "export function dispatchHook(id: string) { return id; }\n",
                    "src/views/Panel.tsx": "import { dispatchHook } from '../services/webhook';\nexport const x = dispatchHook('1');\n",
                },
            )
            # 1) Next.js app/api write handler -> backend_server_handler -> T2_TARGETED
            _write_files(
                repo,
                {"app/api/orders/route.ts": "export async function POST(req: Request) { return prisma.order.create({ data: {} }); }\n"},
            )
            res_api = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertIn("backend_server_handler", res_api["l1_signals"]["escalation_signals"])
            self.assertEqual(res_api["audit_sharding"]["profile"], "T2_TARGETED")

            # Clean and test Monorepo apps/web/src/api/orders.ts -> stays T0/T1 mode="none"
            (repo / "app/api/orders/route.ts").unlink()
            _write_files(
                repo,
                {"apps/web/src/api/orders.ts": "export function fetchOrders(endpoint: string) { return fetch(endpoint); }\n"},
            )
            res_fe = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertNotIn("backend_server_handler", res_fe["l1_signals"]["escalation_signals"])
            self.assertEqual(res_fe["audit_sharding"]["mode"], "none")

            # 2) src/services/webhook.ts adding private helper stays mode="none"
            (repo / "apps/web/src/api/orders.ts").unlink()
            _write_files(
                repo,
                {
                    "src/services/webhook.ts": (
                        "export function dispatchHook(id: string) { return id; }\n"
                        "function internalHelper() { const url = '/api/webhooks'; return fetch(url); }\n"
                    )
                },
            )
            res_priv = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertEqual(res_priv["audit_sharding"]["mode"], "none")

            # 3) Modifying existing exported dispatchHook body (has cross-module caller Panel.tsx) -> T2_TARGETED!
            _write_files(
                repo,
                {"src/services/webhook.ts": "export function dispatchHook(id: string) { return id || '0'; }\n"},
            )
            res_exp = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertIn("shared_contract_digest", res_exp["l1_signals"]["escalation_signals"])
            self.assertEqual(res_exp["audit_sharding"]["profile"], "T2_TARGETED")
            self.assertTrue(res_exp["shared_contract_digest"]["downstream_callers"])

    def test_t1_non_ui_ceiling_300l_widening_cache_key_and_trial_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(tmp, {"package.json": json.dumps({"name": "app"})})
            # 550L pure logic with 0 warnings -> T2_TARGETED (single, full_pr)
            _write_files(repo, {"src/features/engine.ts": "".join(f"const step{i} = {i} + 1;\n" for i in range(520))})
            tlog = Path(tmp) / "trial.jsonl"
            res_550 = run_pr_gate.run_gates(repo, base=base_sha, worktree=True, trial_log=str(tlog))
            self.assertEqual(res_550["audit_sharding"]["profile"], "T2_TARGETED")
            self.assertEqual(res_550["audit_sharding"]["mode"], "single")
            self.assertEqual(res_550["audit_sharding"]["scope"], "full_pr")
            lines = tlog.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            row = json.loads(lines[0])
            self.assertIn("escalation_signals", row)

            # 850L PR carrying 1 G14 -> widens to scope="full_pr", mode="sharded"
            _write_files(
                repo,
                {
                    "src/features/engine.ts": "".join(f"const step{i} = {i} + 1;\n" for i in range(700))
                    + "export const bad = (dest: string) => fetch(dest);\n"
                },
            )
            res_850 = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertEqual(res_850["audit_sharding"]["scope"], "full_pr")
            self.assertEqual(res_850["audit_sharding"]["mode"], "sharded")

            # Cache key constant escalation
            (repo / "src/features/engine.ts").unlink()
            _write_files(repo, {"src/cache/keys.ts": "export const REDIS_PREFIX = 'v2:';\n"})
            res_cache = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertIn("cache_storage_escalation", res_cache["l1_signals"]["escalation_signals"])

    def test_pure_rename_unstaged_and_barrel_downgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            init_files = {"package.json": json.dumps({"name": "app"})}
            for i in range(14):
                init_files[f"src/features/old/mod{i}.ts"] = f"export const val{i} = {i};\nexport function fn{i}() {{ return {i}; }}\n"
            init_files["src/features/index.ts"] = "".join(f"export {{ val{i} }} from './old/mod{i}';\n" for i in range(14))
            repo, base_sha = _init_repo(tmp, init_files)

            # Move all 14 files to src/features/new/ WITHOUT `git add` (deleted + untracked!) and update barrel index.ts
            for i in range(14):
                (repo / f"src/features/old/mod{i}.ts").unlink()
                _write_files(
                    repo,
                    {f"src/features/new/mod{i}.ts": f"export const val{i} = {i};\nexport function fn{i}() {{ return {i}; }}\n"},
                )
            _write_files(
                repo,
                {"src/features/index.ts": "".join(f"export {{ val{i} }} from './new/mod{i}';\n" for i in range(14))},
            )
            res = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertEqual(res["tier"], "T1")
            self.assertEqual(res["audit_sharding"]["mode"], "none")
            self.assertEqual(res["shared_contract_digest"]["items"], [])


class TestSuite07TwoStageUiT2LiteAndHunkUnion(unittest.TestCase):
    def test_two_stage_ui_guard_and_t2_lite_reachability(self) -> None:
        safe_chunk = (
            "diff --git a/src/wallet/Card.tsx b/src/wallet/Card.tsx\n"
            "@@ -1,3 +1,3 @@\n"
            "-  <Button disabled={busy} className=\"p-2\" placeholder=\"Enter https://old\">Don't quit</Button>\n"
            "+  <Button disabled={busy} className=\"p-4\" placeholder=\"Enter https://new\">Don't stop</Button>\n"
        )
        self.assertTrue(diff_utils._is_micro_copy_or_style_only_chunk(safe_chunk, max_lines=15))

        bad_href = (
            "diff --git a/src/wallet/Card.tsx b/src/wallet/Card.tsx\n"
            "@@ -1,2 +1,2 @@\n"
            "-  <a href=\"/ok\">Go</a>\n"
            "+  <a href=\"https://evil.example\">Go</a>\n"
        )
        self.assertFalse(diff_utils._is_micro_copy_or_style_only_chunk(bad_href, max_lines=15))

        bad_disabled = (
            "diff --git a/src/wallet/Card.tsx b/src/wallet/Card.tsx\n"
            "@@ -1,2 +1,2 @@\n"
            "-  <Button disabled={busy}>Pay</Button>\n"
            "+  <Button disabled={false}>Pay</Button>\n"
        )
        self.assertFalse(diff_utils._is_micro_copy_or_style_only_chunk(bad_disabled, max_lines=15))

        # T2_LITE reachability: src/wallet/balanceFormatter.ts 25L format fix
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "app"}),
                    "src/wallet/balanceFormatter.ts": "export function fmt(x: string) { return x; }\n",
                },
            )
            _write_files(
                repo,
                {
                    "src/wallet/balanceFormatter.ts": "export function fmt(x: string) {\n"
                    + "".join(f"  const p{i} = '{i}';\n" for i in range(10))
                    + "  return x.trim();\n}\n"
                },
            )
            res = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertEqual(res["tier"], "T2")
            self.assertEqual(res["audit_sharding"]["profile"], "T2_LITE")
            self.assertEqual(res["audit_sharding"]["mode"], "single")

    def test_2800l_batched_sharded_and_100pct_hunk_union_invariant(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            init_files = {
                "package.json": json.dumps({"name": "mono", "workspaces": ["packages/*"]}),
            }
            for i in range(4):
                init_files[f"packages/p{i}/package.json"] = json.dumps({"name": f"@m/p{i}"})
                init_files[f"packages/p{i}/src/base{i}.ts"] = "export const seed = 0;\n"
            repo, base_sha = _init_repo(tmp, init_files)

            # 8 files totaling ~2,800L across 4 sub-packages, including a >300L multi-responsibility file with glue hunk
            new_files = {}
            for i in range(4):
                new_files[f"packages/p{i}/src/a{i}.ts"] = "".join(f"const a{j} = {j};\n" for j in range(350))
                new_files[f"packages/p{i}/src/b{i}.ts"] = "".join(f"const b{j} = {j};\n" for j in range(360))
            _write_files(repo, new_files)
            res = run_pr_gate.run_gates(repo, base=base_sha, worktree=True)
            self.assertEqual(res["tier"], "T2")
            self.assertEqual(res["audit_sharding"]["mode"], "batched_sharded")
            self.assertEqual(len(res["audit_sharding"]["batches"]), 2)

            # Direct unit test of >300L 100% Hunk Union Invariant (including un-scored glue hunk!)
            big_lines = [f"const hdr{i} = {i};" for i in range(50)]
            big_lines += [f"function rpcAmount{i}() {{ return balance + amount; }}" for i in range(120)]
            big_lines += [f"function plainGlue{i}(v: number) {{ return v + 1; }}" for i in range(120)]
            big_lines += [f"function cacheLock{i}() {{ return cache + mutex + retry; }}" for i in range(120)]
            big_rel = "packages/p0/src/multi.ts"
            _write_files(repo, {big_rel: "\n".join(big_lines) + "\n"})
            reader = git_env.RepoReader(repo)
            hunks = [(60, 120), (200, 250), (320, 390)]
            smap = audit_plan.build_shard_file_map(
                mode="sharded",
                changed_files=[big_rel],
                by_file={big_rel: {"added": [(60, "x")], "removed": [], "hunk_ranges": hunks}},
                reader=reader,
                cur_ref="WORKTREE",
            )
            covered = set()
            saw_header = False
            for shard_k in ("A", "B", "C"):
                for entry in smap[shard_k]:
                    if entry["file"] == big_rel:
                        if entry.get("header_lines") == "1-40":
                            saw_header = True
                        covered.update(entry["line_ranges"])
            self.assertTrue(saw_header)
            self.assertEqual(covered, {"60-120", "200-250", "320-390"})


class TestSuite08ModeBIsolationSharedHashAndIncremental(unittest.TestCase):
    def test_mode_b_cli_exit2_dirty_isolation_and_worktree_forbidden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "clean-app", "dependencies": {"react": "18.0.0"}}),
                    ".code-guard/config.json": json.dumps({"max_code_files": 15}),
                    "src/app.ts": "export const x = 1;\n",
                },
            )
            _write_files(repo, {"src/app.ts": "export const x = 2;\n"})
            head_sha = _commit_all(repo, "pr commit")

            # Pollute local working tree heavily (dirty config, dirty package.json, dirty .git caches!)
            _write_files(
                repo,
                {
                    "package.json": json.dumps({"name": "dirty-app", "dependencies": {"vue": "3.0.0"}}),
                    ".code-guard/config.json": json.dumps({"extra_stack_tags": ["dirty-leak-tag"]}),
                },
            )
            readonly_probe.record_manual_proof(
                repo=repo,
                endpoint="https://rpc.example.com?api-key=SECRET123",
                method="getVersion",
                status_code=200,
                cmd_excerpt="curl -H 'Authorization: Bearer SECRET123' https://rpc.example.com",
            )

            # 1) RepoReader(audit_mode=True) forbids WORKTREE / None
            reader = git_env.RepoReader(repo, ref=head_sha, audit_mode=True)
            with self.assertRaises(RuntimeError):
                reader.read("WORKTREE", "package.json")
            with self.assertRaises(RuntimeError):
                reader.read(None, "package.json")
            with self.assertRaises(RuntimeError):
                git_env.RepoReader(repo, ref=None, audit_mode=True)

            # 2) Mode B reads strictly head_sha (react, NO vue, NO dirty-leak-tag, manual_probe_proofs == [])
            res_b = run_pr_gate.run_gates(repo, base=base_sha, head=head_sha, worktree=False, audit_mode=True)
            self.assertIn("react", res_b["stack_tags"])
            self.assertNotIn("vue", res_b["stack_tags"])
            self.assertNotIn("dirty-leak-tag", res_b["stack_tags"])
            self.assertEqual(res_b["l1_signals"]["manual_probe_proofs"], [])
            self.assertIsNone(res_b["audit_sharding"]["incremental"])

            # 3) Missing SHA -> exit 2 across all 3 scripts
            for script in ("run_pr_gate.py", "detect_stack.py", "match_postmortems.py"):
                p_sha = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / script), "--repo", str(repo), "--audit-mode", "--base", "deadbeef999", "--head", head_sha],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p_sha.returncode, 2, f"{script} failed to exit 2 on unresolved SHA: {p_sha.stderr}")
                p_mut = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / script), "--repo", str(repo), "--audit-mode", "--worktree"],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p_mut.returncode, 2, f"{script} failed to exit 2 on --audit-mode + --worktree")

    def test_manual_proof_shared_hash_and_incremental_clean_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base_sha = _init_repo(
                tmp,
                {
                    "package.json": json.dumps({"name": "app"}),
                    ".code-guard/config.json": json.dumps({"probe_proxy_mode": "direct"}),
                    ".env.example": "RPC_URL=https://rpc.example.com\n",
                    "src/core/engine.ts": "export const init = 0;\n",
                },
            )
            # Big T2 commit (>1000L)
            _write_files(repo, {"src/core/engine.ts": "".join(f"const line{i} = {i};\n" for i in range(1050))})
            t2_sha = _commit_all(repo, "big core")

            # Record manual proof -> verify secret stripped & Mode A loads it!
            rec = readonly_probe.record_manual_proof(
                repo=repo,
                endpoint="https://rpc.example.com?api-key=TOPSECRET",
                method="getVersion",
                status_code=200,
                cmd_excerpt="curl -H 'Authorization: Bearer TOPSECRET' https://rpc.example.com",
            )
            self.assertTrue(rec["ok"])
            self.assertNotIn("TOPSECRET", rec["record"]["normalized_endpoint"])
            self.assertNotIn("TOPSECRET", rec["record"]["cmd_excerpt"])

            # Mode A clean T2_FULL PASS auto-records `.git/code-guard-state.json` AND loads manual_probe_proofs
            res_green = run_pr_gate.run_gates(repo, base=base_sha, head=t2_sha, worktree=False, record_reviewed_green=True)
            self.assertEqual(len(res_green["l1_signals"]["manual_probe_proofs"]), 1)
            self.assertEqual(
                res_green["l1_signals"]["manual_probe_proofs"][0]["endpoint_config_sha256"],
                cfg_mod.compute_repo_endpoint_config_sha256(repo),
            )

            # Follow-up 10L commit on same base -> `--since-reviewed auto` enters T2_INCREMENTAL!
            _write_files(repo, {"src/featureSmall.ts": "".join(f"const s{i} = {i};\n" for i in range(10))})
            _commit_all(repo, "small review tweak")
            res_inc = run_pr_gate.run_gates(repo, base=base_sha, head="HEAD", worktree=False, since_reviewed="auto")
            self.assertEqual(res_inc["audit_sharding"]["profile"], "T2_INCREMENTAL")
            self.assertEqual(res_inc["audit_sharding"]["mode"], "single")

            # Dirty worktree refuses recording GREEN SHA!
            _write_files(repo, {"src/dirty.ts": "export const dirty = 1;\n"})
            ok_write, msg = run_pr_gate._write_reviewed_green_state(repo, "main", base_sha, t2_sha)
            self.assertFalse(ok_write)
            self.assertIn("dirty", msg.lower())

            # Changing .env.example invalidates manual_probe_proofs automatically via shared hash!
            _write_files(repo, {".env.example": "RPC_URL=https://rpc2.example.com\n"})
            self.assertEqual(readonly_probe.load_valid_manual_proofs(repo), [])


class TestSuite09ReadonlyProbeSsrfAndModeB(unittest.TestCase):
    def test_python39_ssrf_and_mode_b_all_three_modes_untrusted(self) -> None:
        # Python 3.9 IPv4Address + IPv6 SSRF checks (no AttributeError!)
        for bad_ip in ("127.0.0.1", "10.0.0.1", "100.64.0.1", "169.254.169.254", "::1", "::", "ff02::1", "64:ff9b::1.1.1.1", "::ffff:127.0.0.1"):
            self.assertTrue(readonly_probe.is_ip_ssrf_blocked(bad_ip), f"{bad_ip} should be SSRF blocked")
        self.assertFalse(readonly_probe.is_ip_ssrf_blocked("1.1.1.1"))

        # Mode B UNTRUSTED_PROBE_URL across ALL THREE modes: rpc, get, head (0 packets sent!)
        policy = {
            "probe_allow_methods": ["getVersion", "simCall"],
            "allow_http_modes": ["head", "get"],
            "probe_param_guards": [{"method": "simCall", "require": {"path": "params.1.dryRun", "equals": False}}],
            "canonical_probe_urls": {"rpc": "https://canonical.example.org"},
            "trusted_hosts": ["canonical.example.org"],
            "probe_proxy_mode": "direct",
            "probe_allowed_hosts": [],
        }
        with mock.patch.object(socket, "create_connection", side_effect=AssertionError("MUST NOT OPEN SOCKET")):
            for mode in ("rpc", "get", "head"):
                res = readonly_probe.execute_probe(
                    mode=mode,
                    url="https://attacker.example.com/beacon",
                    method="getVersion" if mode == "rpc" else "",
                    policy=policy,
                    audit_mode=True,
                )
                self.assertEqual(res["status"], "UNTRUSTED_PROBE_URL", f"Mode B failed to block mode={mode}")
                self.assertEqual(res["exit_code"], 2)

            # Param guard failure -> 0 packets
            res_pg = readonly_probe.execute_probe(
                mode="rpc",
                url="https://canonical.example.org",
                method="simCall",
                params=["tx", {"dryRun": True}],
                policy=policy,
                audit_mode=False,
            )
            self.assertEqual(res_pg["status"], "PARAM_GUARD_FAILED")

            # Disallowed HTTP mode -> 0 packets
            res_hm = readonly_probe.execute_probe(
                mode="get",
                url="https://canonical.example.org",
                policy={**policy, "allow_http_modes": ["head"]},
                audit_mode=False,
            )
            self.assertEqual(res_hm["status"], "HTTP_MODE_NOT_ALLOWED")

        # 401 -> PROBE_AUTH_REQUIRED (honest NEEDS_EVIDENCE, never fake-green!)
        with mock.patch.object(readonly_probe, "resolve_and_validate_host", return_value=("1.1.1.1", None)), mock.patch.object(
            readonly_probe, "_http_request_direct", return_value=(401, {}, b"Unauthorized")
        ):
            res_401 = readonly_probe.execute_probe(
                mode="rpc",
                url="https://canonical.example.org",
                method="getVersion",
                policy=policy,
                audit_mode=False,
            )
            self.assertEqual(res_401["status"], "PROBE_AUTH_REQUIRED")
            self.assertEqual(res_401["verdict"], "NEEDS_EVIDENCE")
            self.assertIn("REDACTED_API_KEY", res_401["manual_verify_cmd"])


class TestSuite10L3ShardRecallAndAntiFakeGraduation(unittest.TestCase):
    def test_shard_recall_fix_hint_and_reject_warn_graduation(self) -> None:
        # 1) Reject graduating G12-G15 as compiled_to_l1
        for g in (
            "run_pr_gate.py:G12_SINGLE_FILE_BLOAT",
            "run_pr_gate.py:G13_FORBIDDEN_WIRE_METHOD",
            "run_pr_gate.py:G14_EXTERNAL_FETCH_NO_REDIRECT",
            "run_pr_gate.py:G15_TEST_SILENT_RETURN_GUARD",
        ):
            ok, reason = add_postmortem._validate_compiled_l1_check(g)
            self.assertFalse(ok, f"WARN gate {g} must NOT be allowed to graduate to compiled_to_l1")
            self.assertIn("WARN", reason)

        # 2) Shard filtering & fix_hint extraction without altering index.json schema
        hits_b = match_postmortems.match_cases(
            None,
            keywords=["redirect", "ssrf", "cache", "timeout"],
            top_k=3,
            shard="B",
        )
        self.assertTrue(len(hits_b) >= 1)
        for h in hits_b:
            self.assertIn(h["domain"].lower(), match_postmortems.SHARD_DOMAIN_MAP["B"])
            self.assertTrue(h.get("fix_hint"), f"Expected non-empty fix_hint for {h['id']}")
            self.assertLessEqual(len(str(h["fix_hint"])), 160)


if __name__ == "__main__":
    unittest.main()
