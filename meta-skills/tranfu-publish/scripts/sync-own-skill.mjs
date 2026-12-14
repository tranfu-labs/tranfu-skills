#!/usr/bin/env node
/**
 * Deterministic Own-Skill Sync Helper for tranfu-publish (`update-own` path).
 *
 * Syncs a locally edited skill (from ~/.agents/skills/, ~/.claude/skills/,
 * ~/.codex/skills/, or explicit --src) into `<repo>/own-skills/<name>/`:
 *   - Preserves tranfu-skills-only metadata: README.md, README.zh.md, agents/, assets/, cases/
 *   - Preserves SKILL.md YAML frontmatter, bumps version (default: patch), updates `updated_at`,
 *     and replaces the Markdown body with the local source body
 *   - Mirror-syncs all other files & subdirectories (references/, scripts/, templates/, etc.)
 *     so zero edits are missed and deleted source files do not linger
 *
 * Usage:
 *   node meta-skills/tranfu-publish/scripts/sync-own-skill.mjs --name <skill-name> [--src <dir>] [--bump patch|minor|major|none] [--dry-run]
 */
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PRESERVE_TOP_LEVEL = new Set([
  "README.md",
  "README.zh.md",
  "agents",
  "assets",
  "cases",
  ".DS_Store",
]);

function parseArgs(argv) {
  const args = { bump: "patch", dryRun: false };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--name") args.name = argv[++i];
    else if (a === "--src") args.src = argv[++i];
    else if (a === "--repo") args.repo = argv[++i];
    else if (a === "--bump") args.bump = argv[++i];
    else if (a === "--dry-run") args.dryRun = true;
    else if (a === "--help" || a === "-h") args.help = true;
  }
  return args;
}

function splitFrontmatter(markdown) {
  const m = markdown.match(/^(---\r?\n[\s\S]*?\r?\n---)(\r?\n|$)([\s\S]*)$/);
  if (!m) return { frontmatter: null, body: markdown };
  return { frontmatter: m[1], body: m[3] };
}

function bumpSemver(ver, mode) {
  const m = String(ver || "0.1.0").trim().match(/^(\d+)\.(\d+)\.(\d+)(.*)$/);
  if (!m || mode === "none") return ver;
  let [, maj, min, pat, suffix] = m;
  maj = Number(maj);
  min = Number(min);
  pat = Number(pat);
  if (mode === "major") return `${maj + 1}.0.0${suffix}`;
  if (mode === "minor") return `${maj}.${min + 1}.0${suffix}`;
  return `${maj}.${min}.${pat + 1}${suffix}`;
}

function updateFrontmatterMeta(fm, bumpMode) {
  const today = new Date().toISOString().slice(0, 10);
  let oldVersion = "0.1.0";
  let newVersion = "0.1.0";

  let out = fm.replace(/^version:\s*([^\r\n]+)$/m, (_, v) => {
    oldVersion = v.trim().replace(/^["']|["']$/g, "");
    newVersion = bumpSemver(oldVersion, bumpMode);
    return `version: ${newVersion}`;
  });

  if (/^updated_at:/m.test(out)) {
    out = out.replace(/^updated_at:\s*[^\r\n]+$/m, `updated_at: ${today}`);
  } else {
    out = out.replace(/\r?\n---$/, `\nupdated_at: ${today}\n---`);
  }

  return { frontmatter: out, oldVersion, newVersion, today };
}

function findLocalSource(name) {
  const home = homedir();
  const candidates = [
    join(home, ".agents", "skills", name),
    join(home, ".claude", "skills", name),
    join(home, ".codex", "skills", name),
  ];
  for (const c of candidates) {
    if (existsSync(join(c, "SKILL.md"))) return c;
  }
  return null;
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help || (!args.name && !args.src)) {
    console.log("Usage: node sync-own-skill.mjs --name <skill> [--src <dir>] [--repo <dir>] [--bump patch|minor|major|none] [--dry-run]");
    process.exit(args.help ? 0 : 1);
  }

  const scriptDir = dirname(fileURLToPath(import.meta.url));
  const repoDir = resolve(args.repo || join(scriptDir, "..", "..", ".."));
  const srcDir = args.src ? resolve(args.src) : findLocalSource(args.name);
  if (!srcDir || !existsSync(join(srcDir, "SKILL.md"))) {
    console.error(`ERROR: local skill source not found (checked --src and ~/.{agents,claude,codex}/skills/${args.name || ""})`);
    process.exit(1);
  }

  const skillName = args.name || basename(srcDir);
  const dstDir = join(repoDir, "own-skills", skillName);
  const dstSkillMd = join(dstDir, "SKILL.md");
  if (!existsSync(dstSkillMd)) {
    console.error(`ERROR: ${dstSkillMd} does not exist. Use first-time 'own' publish path instead.`);
    process.exit(1);
  }

  // 1. Merge SKILL.md: preserve tranfu frontmatter (+ bump version & updated_at), replace body from $SRC
  const dstParsed = splitFrontmatter(readFileSync(dstSkillMd, "utf8"));
  const srcParsed = splitFrontmatter(readFileSync(join(srcDir, "SKILL.md"), "utf8"));
  if (!dstParsed.frontmatter) {
    console.error(`ERROR: missing YAML frontmatter in ${dstSkillMd}`);
    process.exit(1);
  }
  const { frontmatter: nextFm, oldVersion, newVersion } = updateFrontmatterMeta(dstParsed.frontmatter, args.bump);
  const mergedSkillMd = `${nextFm}\n${srcParsed.body.replace(/^\r?\n/, "\n")}`;

  // 2. Plan mirror sync of non-preserved top-level entries
  const srcEntries = readdirSync(srcDir).filter((e) => !PRESERVE_TOP_LEVEL.has(e) && e !== "SKILL.md" && !e.startsWith("."));
  const dstEntries = readdirSync(dstDir).filter((e) => !PRESERVE_TOP_LEVEL.has(e) && e !== "SKILL.md" && !e.startsWith("."));
  const toDelete = dstEntries.filter((e) => !srcEntries.includes(e));

  console.log(`SYNC-OWN: ${skillName}`);
  console.log(`  src: ${srcDir}`);
  console.log(`  dst: ${dstDir}`);
  console.log(`  version: ${oldVersion} -> ${newVersion} (bump=${args.bump})`);
  console.log(`  sync entries: ${srcEntries.join(", ") || "(SKILL.md only)"}`);
  if (toDelete.length) console.log(`  remove stale: ${toDelete.join(", ")}`);
  console.log(`  preserved: ${[...PRESERVE_TOP_LEVEL].filter((e) => e !== ".DS_Store").join(", ")}`);
  console.log(`  suggested branch: skill/${skillName}-v${newVersion.replace(/\./g, "")}`);
  console.log(`  1-click PR URL: https://github.com/tranfu-labs/tranfu-skills/pull/new/skill/${skillName}-v${newVersion.replace(/\./g, "")}`);

  if (args.dryRun) {
    console.log("DRY-RUN: no files modified.");
    return;
  }

  writeFileSync(dstSkillMd, mergedSkillMd, "utf8");
  for (const stale of toDelete) {
    rmSync(join(dstDir, stale), { recursive: true, force: true });
  }
  for (const entry of srcEntries) {
    const s = join(srcDir, entry);
    const d = join(dstDir, entry);
    if (existsSync(d)) rmSync(d, { recursive: true, force: true });
    if (statSync(s).isDirectory()) mkdirSync(d, { recursive: true });
    cpSync(s, d, { recursive: true });
  }

  console.log("SYNC-OWN: DONE. Next run: npm run validate");
}

main();
