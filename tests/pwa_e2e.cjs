/* 网页版端到端测试（无头 Edge，需先运行 tests/pwa_core.test.mjs 生成示例 PDF）：
 * 手机流程：预览、放置印章、手写签名、拖动、选择字体生成签名、跨页、下载、离线只签名
 * 电脑端：宽屏双栏布局、签名字体切换、下载
 * 运行：node tests/pwa_e2e.cjs
 */
const path = require('path');
const fs = require('fs');
const { spawn } = require('child_process');
const { chromium } = require('playwright-core');

const root = path.resolve(__dirname, '..');
const outDir = path.join(root, '.tmp/pwa-e2e');
fs.mkdirSync(outDir, { recursive: true });
const EDGE = process.env.EDGE_PATH ||
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const PORT = 8137;
const BASE = `http://127.0.0.1:${PORT}/`;
const srcPdf = path.join(root, '.tmp/pwa-test/src_A.pdf');
if (!fs.existsSync(srcPdf)) {
  console.error('缺少 .tmp/pwa-test/src_A.pdf，请先运行 node --test tests/pwa_core.test.mjs');
  process.exit(1);
}

const pdfLibMod = { exports: {} };
new Function('module', 'exports', fs.readFileSync(
  path.join(root, 'docs/vendor/pdf-lib.min.js'), 'utf8'))(pdfLibMod, pdfLibMod.exports);
const { PDFDocument } = pdfLibMod.exports;

function assert(cond, msg) {
  if (!cond) throw new Error('断言失败：' + msg);
}

async function pdfPages(file) {
  const doc = await PDFDocument.load(fs.readFileSync(file));
  return doc.getPageCount();
}

async function waitServer(url) {
  for (let i = 0; i < 50; i++) {
    try { const r = await fetch(url); if (r.ok) return; } catch { /* retry */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error('预览服务器未启动');
}

function collectErrors(page, errors) {
  page.on('pageerror', (e) => errors.push('pageerror: ' + e));
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push('console: ' + m.text());
  });
}

async function waitPreview(page, errors = []) {
  try {
    await page.waitForSelector('#previewWrap:not([hidden])', { timeout: 30000 });
    await page.waitForFunction(() => {
      const c = document.getElementById('previewCanvas');
      return c && c.width > 50;
    }, null, { timeout: 20000 });
  } catch (e) {
    const msg = await page.textContent('#previewMsg').catch(() => '');
    throw new Error(`预览未加载，页面提示：${msg}；控制台：${errors.join('; ')}`);
  }
}

async function tapPreview(page, fx, fy) {
  const box = page.locator('#previewWrap');
  const b = await box.boundingBox();
  await box.click({ position: { x: Math.round(b.width * fx), y: Math.round(b.height * fy) } });
}

async function waitFontLoaded(page, face) {
  await page.waitForFunction((name) => [...document.fonts]
    .some((f) => f.family.replace(/"/g, '') === name && f.status === 'loaded'), face,
  { timeout: 20000 });
  await page.waitForFunction(() => {
    const c = document.getElementById('signPreview');
    return c && !c.hidden && c.width > 10;
  }, null, { timeout: 10000 });
  await page.waitForTimeout(100);
}

async function seamInfo(page, expectTitle) {
  await page.waitForFunction((t) => {
    const el = document.querySelector('.seam-item');
    const img = el && el.querySelector('img');
    return el && el.title === t && img && img.naturalWidth > 0;
  }, expectTitle, { timeout: 10000 });
  return page.evaluate(() => {
    const el = document.querySelector('.seam-item');
    const wrap = document.getElementById('previewWrap').getBoundingClientRect();
    const r = el.getBoundingClientRect();
    return {
      src: el.querySelector('img').src,
      right: (r.right - wrap.left) / wrap.width,
      width: r.width / wrap.width,
    };
  });
}

async function runAndDownload(page, file) {
  await page.click('#runBtn');
  const link = page.locator('#results a').first();
  await link.waitFor({ timeout: 30000 });
  const [dl] = await Promise.all([page.waitForEvent('download'), link.click()]);
  await dl.saveAs(file);
  return dl.suggestedFilename();
}

(async () => {
  // Windows 上 python -m http.server 可能把 .mjs 当 text/plain，浏览器会拒绝模块脚本
  const serve = [
    'import http.server, mimetypes',
    "mimetypes.add_type('text/javascript', '.mjs')",
    `http.server.ThreadingHTTPServer(('127.0.0.1', ${PORT}), http.server.SimpleHTTPRequestHandler).serve_forever()`,
  ].join('\n');
  const server = spawn('python', ['-c', serve], {
    cwd: path.join(root, 'docs'), stdio: 'ignore',
  });
  let browser;
  try {
    await waitServer(BASE);
    browser = await chromium.launch({
      executablePath: fs.existsSync(EDGE) ? EDGE : undefined,
      channel: fs.existsSync(EDGE) ? undefined : 'msedge',
      headless: true,
    });
    console.log('浏览器版本：' + browser.version());

    // ---------- 手机流程（含离线） ----------
    const mctx = await browser.newContext({
      acceptDownloads: true, viewport: { width: 390, height: 844 }, deviceScaleFactor: 2,
      isMobile: true, hasTouch: true, locale: 'zh-CN',
    });
    const mp = await mctx.newPage();
    const mErrors = [];
    collectErrors(mp, mErrors);
    await mp.goto(BASE);
    await mp.evaluate(() => navigator.serviceWorker.ready.then(() => true));
    await mp.reload();
    await mp.waitForFunction(() => !!navigator.serviceWorker.controller);

    await mp.setInputFiles('#pdfInput', srcPdf);
    await waitPreview(mp, mErrors);
    assert((await mp.textContent('#pageInfo')).includes('第 1 / 5 页'), '页码显示');
    assert(await mp.locator('.seam-item').count() === 0, '未选印章时不应显示骑缝条');

    await mp.setInputFiles('#sealInput', path.join(root, 'tests/fixtures/seal.png'));
    // 预览当前页贴出骑缝章对应的一条（默认右侧、5 页的第 1 条）
    const seam1 = await seamInfo(mp, '骑缝章第 1/5 条');
    assert(seam1.right > 0.99 && seam1.right < 1.001 && seam1.width > 0.005 && seam1.width < 0.1,
      `骑缝条第 1 条位置异常：${JSON.stringify({ right: seam1.right, width: seam1.width })}`);
    await mp.click('#toolSeal');
    await mp.waitForSelector('#toolSeal.active');
    await tapPreview(mp, 0.30, 0.40);
    assert((await mp.textContent('#placeList')).includes('已放置 1 项'), '放置印章');

    // 手写签名板
    await mp.click('#toolSign');
    await mp.waitForSelector('#signPad[open]');
    const pad = await mp.locator('#padCanvas').boundingBox();
    await mp.mouse.move(pad.x + pad.width * 0.2, pad.y + pad.height * 0.4);
    await mp.mouse.down();
    for (let i = 1; i <= 12; i++) {
      const f = i / 12;
      await mp.mouse.move(pad.x + pad.width * (0.2 + 0.6 * f),
        pad.y + pad.height * (0.4 + 0.2 * Math.sin(f * Math.PI * 2)));
    }
    await mp.mouse.up();
    await mp.click('#padOk');
    await mp.waitForFunction(() => !document.getElementById('signPad').open);
    await tapPreview(mp, 0.35, 0.72);
    assert((await mp.textContent('#placeList')).includes('2 项'), '放置手写签名');

    // 拖动最后放置的签名
    const item = mp.locator('.place-item').last();
    const sb = await item.boundingBox();
    await mp.mouse.move(sb.x + sb.width / 2, sb.y + sb.height / 2);
    await mp.mouse.down();
    await mp.mouse.move(sb.x + sb.width / 2 + 40, sb.y + sb.height / 2 - 20, { steps: 5 });
    await mp.mouse.up();

    // 输入姓名 + 选择手写字体生成签名
    await mp.click('#toolType');
    await mp.fill('#signName', '张三');
    const fontOptions = await mp.locator('#signFont option').allTextContents();
    assert(fontOptions.length >= 3 && fontOptions.some((t) => t.includes('行书')), '签名字体选项');
    await mp.selectOption('#signFont', 'longcang');
    await waitFontLoaded(mp, 'PDFSignLC');
    await mp.click('#signGenBtn');
    await tapPreview(mp, 0.70, 0.72);
    assert((await mp.textContent('#placeList')).includes('3 项'), '放置字体签名');

    // 第 2 页放整枚印章；翻页后骑缝条换成第 2 条
    await mp.click('#nextPage');
    await mp.waitForFunction(() => document.getElementById('pageInfo').textContent.includes('第 2 /'));
    const seam2 = await seamInfo(mp, '骑缝章第 2/5 条');
    assert(seam2.src !== seam1.src, '翻页后骑缝条未切换');
    await mp.click('#toolSeal');
    await mp.waitForSelector('#toolSeal.active');
    await tapPreview(mp, 0.50, 0.50);
    assert((await mp.textContent('#placeList')).includes('第 2 页：1 枚印章'), '第 2 页放置印章');
    await mp.screenshot({ path: path.join(outDir, 'mobile.png'), fullPage: true });

    const fullName = await runAndDownload(mp, path.join(outDir, 'full.pdf'));
    assert(fullName === 'src_A_骑缝章.pdf', '输出文件名：' + fullName);
    assert(await pdfPages(path.join(outDir, 'full.pdf')) === 5, '输出 PDF 页数');

    // 离线：只放字体签名，不选印章图片
    await mctx.setOffline(true);
    await mp.reload();
    await mp.waitForSelector('#runBtn');
    await mp.setInputFiles('#pdfInput', srcPdf);
    await waitPreview(mp, mErrors);
    await mp.click('#toolType');
    await mp.fill('#signName', '李四');
    await mp.selectOption('#signFont', 'longcang');
    await waitFontLoaded(mp, 'PDFSignLC');
    await mp.click('#signGenBtn');
    await tapPreview(mp, 0.5, 0.8);
    assert((await mp.textContent('#placeList')).includes('已放置 1 项'), '离线放置签名');
    const signName = await runAndDownload(mp, path.join(outDir, 'signonly.pdf'));
    assert(signName === 'src_A_已签章.pdf', '只签名输出文件名：' + signName);
    assert(await pdfPages(path.join(outDir, 'signonly.pdf')) === 5, '只签名 PDF 页数');
    assert(mErrors.length === 0, '手机端控制台报错：' + mErrors.join('; '));
    console.log('[ok] 手机流程（预览/签章/手写/字体签名/离线只签名）');
    await mctx.close();

    // ---------- 电脑宽屏布局 ----------
    const dctx = await browser.newContext({
      acceptDownloads: true, viewport: { width: 1440, height: 900 }, locale: 'zh-CN',
    });
    const dp = await dctx.newPage();
    const dErrors = [];
    collectErrors(dp, dErrors);
    await dp.goto(BASE);
    await dp.setInputFiles('#pdfInput', srcPdf);
    await waitPreview(dp, dErrors);
    const m = await dp.evaluate(() => {
      const wrap = document.getElementById('previewWrap').getBoundingClientRect();
      const card = document.getElementById('previewCard').getBoundingClientRect();
      const run = document.getElementById('runBtn').getBoundingClientRect();
      return {
        wrap: { x: wrap.x, y: wrap.y, w: wrap.width, h: wrap.height },
        cardW: card.width, runX: run.x,
        overflowX: document.documentElement.scrollWidth - window.innerWidth,
        innerH: window.innerHeight,
      };
    });
    assert(m.overflowX <= 0, '桌面端横向溢出：' + m.overflowX);
    assert(m.wrap.w >= 440, '桌面端预览太小：' + m.wrap.w);
    assert(m.wrap.x > m.runX && m.wrap.y < 300, '桌面端不是双栏布局');
    assert(m.wrap.h <= m.innerH - 180, '桌面端预览超出窗口：' + m.wrap.h);

    // 切换字体时预览内容确实不同
    await dp.click('#toolType');
    await dp.fill('#signName', '张三');
    await dp.selectOption('#signFont', 'longcang');
    await waitFontLoaded(dp, 'PDFSignLC');
    const sigA = await dp.evaluate(() => document.getElementById('signPreview').toDataURL());
    await dp.selectOption('#signFont', 'mashanzheng');
    await waitFontLoaded(dp, 'PDFSignMS');
    const sigB = await dp.evaluate(() => document.getElementById('signPreview').toDataURL());
    assert(sigA !== sigB, '切换签名字体后预览没有变化');

    await dp.setInputFiles('#sealInput', path.join(root, 'tests/fixtures/seal.png'));
    await dp.click('#toolSeal');
    await dp.waitForSelector('#toolSeal.active');
    await tapPreview(dp, 0.35, 0.45);
    await dp.click('#signGenBtn');
    await tapPreview(dp, 0.35, 0.78);
    assert((await dp.textContent('#placeList')).includes('2 项'), '桌面端放置两项');
    await dp.screenshot({ path: path.join(outDir, 'desktop.png'), fullPage: false });
    const dName = await runAndDownload(dp, path.join(outDir, 'desktop.pdf'));
    assert(dName === 'src_A_骑缝章.pdf', '桌面端输出文件名：' + dName);
    assert(await pdfPages(path.join(outDir, 'desktop.pdf')) === 5, '桌面端 PDF 页数');
    assert(dErrors.length === 0, '桌面端控制台报错：' + dErrors.join('; '));
    console.log('[ok] 电脑宽屏布局 + 签名字体切换');
    await dctx.close();
    console.log('网页版端到端测试通过');
  } finally {
    if (browser) await browser.close();
    server.kill();
  }
})().catch((e) => { console.error(e); process.exit(1); });
