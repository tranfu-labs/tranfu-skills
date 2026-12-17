#!/usr/bin/env node
/**
 * Capture real Storybook story screenshots + deterministic DOM health checks
 * (consoleErrors, pageErrors, horizontalOverflow, brokenImages).
 *
 * Uses the target repo's installed `playwright` / `@playwright/test` and local Chrome
 * (or PLAYWRIGHT_CHANNEL=chromium) without requiring extra global installs.
 */

import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

function parseArgs(argv) {
  const args = { url: 'http://127.0.0.1:6007', stories: [], out: '.', repo: process.cwd(), viewports: ['1280x800'] };
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i];
    if (k === '--url') args.url = argv[++i];
    else if (k === '--stories') args.stories = argv[++i].split(',').map((s) => s.trim()).filter(Boolean);
    else if (k === '--out') args.out = argv[++i];
    else if (k === '--repo') args.repo = argv[++i];
    else if (k === '--viewports') args.viewports = argv[++i].split(',').map((s) => s.trim()).filter(Boolean);
  }
  return args;
}

async function loadPlaywright(repoDir) {
  const req = createRequire(path.join(repoDir, 'package.json'));
  for (const pkg of ['@playwright/test', 'playwright', 'playwright-core']) {
    try {
      const mod = req(pkg);
      if (mod?.chromium) return mod.chromium;
    } catch {
      // try next
    }
  }
  throw new Error(`Could not resolve playwright from ${repoDir}/node_modules`);
}

async function main() {
  const args = parseArgs(process.argv);
  if (args.stories.length === 0) {
    console.error('Usage: capture_stories.mjs --url <storybook-url> --stories id1,id2 --out <dir> [--repo <repo-dir>] [--viewports 1280x800,960x800]');
    process.exit(1);
  }

  fs.mkdirSync(args.out, { recursive: true });
  const chromium = await loadPlaywright(args.repo);
  const channel = process.env.VISUAL_BROWSER === 'chromium' ? undefined : 'chrome';
  const browser = await chromium.launch({ channel, headless: true });

  const results = [];
  let hardFailures = 0;
  const duplicateComponentStories = [];

  // 检查 /index.json：目标 Story 对应的 componentPath 不能被多个不同 .stories.tsx 重复注册
  try {
    const idxRes = await fetch(`${args.url.replace(/\/$/, '')}/index.json`);
    if (idxRes.ok) {
      const idx = await idxRes.json();
      const entries = Object.values(idx.entries || {});
      const targetSet = new Set(args.stories);
      const checkedComponents = new Set();
      for (const e of entries) {
        if (!targetSet.has(e.id) || !e.componentPath || checkedComponents.has(e.componentPath)) continue;
        checkedComponents.add(e.componentPath);
        const files = [...new Set(entries.filter((x) => x.componentPath === e.componentPath).map((x) => x.importPath))];
        if (files.length > 1) {
          duplicateComponentStories.push({ componentPath: e.componentPath, files });
          hardFailures++;
          console.log(`[FAIL] duplicate stories for ${e.componentPath}: ${files.join(', ')}`);
        }
      }
    }
  } catch {
    // 忽略 index.json 不可达（由后续页面加载报错兜底）
  }

  try {
    for (const vpStr of args.viewports) {
      const [width, height] = vpStr.split('x').map(Number);
      const context = await browser.newContext({
        viewport: { width, height },
        timezoneId: 'Asia/Shanghai',
        locale: 'zh-CN',
        colorScheme: 'light',
        deviceScaleFactor: 1,
      });
      const page = await context.newPage();
      await page.route('**/favicon.ico', (route) => route.fulfill({ status: 204, body: '' }));

      for (const storyId of args.stories) {
        const consoleErrors = [];
        const pageErrors = [];
        const onConsole = (msg) => {
          if (msg.type() === 'error') consoleErrors.push(msg.text());
        };
        const onPageError = (err) => pageErrors.push(String(err));
        page.on('console', onConsole);
        page.on('pageerror', onPageError);

        const storyUrl = `${args.url.replace(/\/$/, '')}/iframe.html?id=${encodeURIComponent(storyId)}&viewMode=story`;
        await page.goto(storyUrl, { waitUntil: 'networkidle', timeout: 30_000 });
        await page.waitForSelector('#storybook-root > *, [role="dialog"], [role="alertdialog"]', { timeout: 15_000 });
        await page.waitForTimeout(700);

        const metrics = await page.evaluate(() => {
          const root = document.querySelector('#storybook-root');
          const dialog = document.querySelector('[role="dialog"], [role="alertdialog"]');
          const docOverflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
          const targetRect = (dialog || root)?.getBoundingClientRect() ?? null;
          const brokenImages = Array.from(document.querySelectorAll('img')).filter((img) => !img.complete || img.naturalWidth === 0).length;
          const textLen = (document.body?.innerText || '').trim().length;
          // 检测固定行高表格行/单元格纵向溢出（子元素突破 tr 边界或 td 自身纵向溢出）
          let cellOverflows = 0;
          for (const tr of Array.from(document.querySelectorAll('tbody tr'))) {
            const trRect = tr.getBoundingClientRect();
            if (trRect.height === 0) continue;
            for (const td of Array.from(tr.querySelectorAll('td'))) {
              if (td.scrollHeight > td.clientHeight + 4) {
                cellOverflows++;
                continue;
              }
              const tdRect = td.getBoundingClientRect();
              if (tdRect.bottom > trRect.bottom + 4 || tdRect.top < trRect.top - 4) {
                cellOverflows++;
              }
            }
          }
          return {
            docOverflow,
            cellOverflows,
            rootWidth: targetRect ? Math.round(targetRect.width) : 0,
            rootHeight: targetRect ? Math.round(targetRect.height) : 0,
            brokenImages,
            textLen,
          };
        });

        const safeName = `${storyId.replace(/[^a-zA-Z0-9_-]+/g, '_')}__${vpStr}.png`;
        const shotPath = path.join(args.out, safeName);
        await page.screenshot({ path: shotPath, fullPage: true, animations: 'disabled' });

        page.off('console', onConsole);
        page.off('pageerror', onPageError);

        const failed = consoleErrors.length > 0 || pageErrors.length > 0 || metrics.brokenImages > 0 || metrics.textLen === 0 || metrics.docOverflow > 2 || metrics.cellOverflows > 0;
        if (failed) hardFailures++;
        results.push({
          storyId,
          viewport: vpStr,
          screenshot: shotPath,
          consoleErrors,
          pageErrors,
          ...metrics,
          pass: !failed,
        });
        console.log(`[${failed ? 'FAIL' : 'OK'}] ${storyId} @ ${vpStr} -> ${safeName} (overflow=${metrics.docOverflow}, cellOv=${metrics.cellOverflows}, imgs=${metrics.brokenImages}, errs=${consoleErrors.length + pageErrors.length})`);
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }

  const reportPath = path.join(args.out, 'capture-report.json');
  fs.writeFileSync(reportPath, JSON.stringify({ url: args.url, hardFailures, duplicateComponentStories, results }, null, 2));
  console.log(`CAPTURE_REPORT=${reportPath} hardFailures=${hardFailures}`);
  process.exit(hardFailures > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
