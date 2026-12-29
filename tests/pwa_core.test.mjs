// 离线网页版（docs/）核心逻辑测试：node --test tests/pwa_core.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  parsePages, pageGroups, pageSide, planPlacement, placementRect, toDrawParams,
  stripEdges, outputName, stampPdf, MM,
} from '../docs/seal-core.js';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
// package.json 为 type=module，vendor 的 UMD 文件需要手动按 CommonJS 方式求值
const PDFLib = (() => {
  const code = fs.readFileSync(path.join(root, 'docs/vendor/pdf-lib.min.js'), 'utf8');
  const module = { exports: {} };
  new Function('module', 'exports', code)(module, module.exports);
  return module.exports;
})();
const { PDFDocument, degrees, rgb, StandardFonts } = PDFLib;
const sealBytes = new Uint8Array(fs.readFileSync(path.join(root, 'tests/fixtures/seal.png')));

test('parsePages 与 Python 版语义一致', () => {
  assert.deepEqual(parsePages('', 5), [0, 1, 2, 3, 4]);
  assert.deepEqual(parsePages('全部', 3), [0, 1, 2]);
  assert.deepEqual(parsePages('1-3,5,8-', 10), [0, 1, 2, 4, 7, 8, 9]);
  assert.deepEqual(parsePages('2，4、6', 6), [1, 3, 5]);
  assert.deepEqual(parsePages('-3', 5), [0, 1, 2]);
  assert.deepEqual(parsePages('8-', 10), [7, 8, 9]);
  assert.deepEqual(parsePages(' 3 ; 1~2 ', 5), [0, 1, 2]);
  assert.throws(() => parsePages('abc', 5));
  assert.throws(() => parsePages('0', 5));
  assert.throws(() => parsePages('5-2', 5));
});

test('pageGroups / pageSide / stripEdges', () => {
  assert.deepEqual(pageGroups(4, 0), [[0, 1, 2, 3]]);
  assert.deepEqual(pageGroups(5, 2, [1, 2, 3, 4]), [[1, 2], [3, 4]]);
  assert.deepEqual(pageGroups(3, 0, []), []);
  assert.equal(pageSide({ side: 'right', duplex: false }, 1), 'right');
  assert.equal(pageSide({ side: 'right', duplex: true }, 1), 'left');
  assert.equal(pageSide({ side: 'left', duplex: true }, 1), 'right');
  assert.equal(pageSide({ side: 'left', duplex: true }, 2), 'left');
  assert.deepEqual(stripEdges(100, 3), [0, 33, 67, 100]);
  assert.deepEqual(stripEdges(10, 4), [0, 3, 5, 8, 10]);
});

test('planPlacement 位置与 Python 算法一致', () => {
  const cfg = { side: 'right', size: 40, margin: 0, pos: 0.5, duplex: false };
  const p = planPlacement(cfg, { width: 595, height: 842, rotation: 0 }, 0, 2, 160, 160);
  const seal = 40 * MM;
  assert.ok(Math.abs(p.vh - seal) < 1e-9);
  assert.ok(Math.abs(p.vw - seal / 2) < 1e-9);
  assert.ok(Math.abs(p.vy - (842 - seal) / 2) < 1e-9);
  assert.ok(Math.abs(p.vx - (595 - seal / 2)) < 1e-9);
  const left = planPlacement({ ...cfg, side: 'left', margin: 5, pos: 0.35 },
    { width: 595, height: 842, rotation: 0 }, 0, 2, 160, 160);
  assert.ok(Math.abs(left.vx - 5 * MM) < 1e-9);
  assert.ok(Math.abs(left.vy - (842 - seal) * 0.35) < 1e-9);
  // 旋转 90 度的页面：视觉宽度/高度互换
  const rot = planPlacement(cfg, { width: 595, height: 842, rotation: 90 }, 0, 1, 160, 160);
  assert.ok(Math.abs(rot.vx - (842 - seal)) < 1e-9);
  assert.ok(Math.abs(rot.vy - (595 - seal) / 2) < 1e-9);
});

test('placementRect 按中心点比例和毫米宽度计算视觉矩形', () => {
  const r = placementRect({ width: 500, height: 800, rotation: 0 },
    { x: 0.5, y: 0.25, width: 40 }, 200, 80);
  const w = 40 * MM, h = w * 80 / 200;
  assert.ok(Math.abs(r.vx - (250 - w / 2)) < 1e-9);
  assert.ok(Math.abs(r.vy - (200 - h / 2)) < 1e-9);
  assert.ok(Math.abs(r.vw - w) < 1e-9);
  assert.ok(Math.abs(r.vh - h) < 1e-9);
  // 旋转 90 度：视觉宽高互换
  const rot = placementRect({ width: 500, height: 800, rotation: 90 },
    { x: 0.5, y: 0.5, width: 40 }, 200, 80);
  assert.ok(Math.abs(rot.vx - (400 - w / 2)) < 1e-9);
  assert.ok(Math.abs(rot.vy - (250 - h / 2)) < 1e-9);
});

test('toDrawParams 覆盖 0/90/180/270', () => {
  const rect = { vx: 10, vy: 20, vw: 30, vh: 40 };
  assert.deepEqual(toDrawParams(rect, 500, 800, 0), { x: 10, y: 740, width: 30, height: 40, rotate: 0 });
  assert.deepEqual(toDrawParams(rect, 500, 800, 90), { x: 60, y: 10, width: 30, height: 40, rotate: 90 });
  assert.deepEqual(toDrawParams(rect, 500, 800, 180), { x: 490, y: 60, width: 30, height: 40, rotate: 180 });
  assert.deepEqual(toDrawParams(rect, 500, 800, 270), { x: 440, y: 790, width: 30, height: 40, rotate: 270 });
});

test('outputName 模板与非法字符', () => {
  assert.equal(outputName('合同', { suffix: '_骑缝章' }, 1, '章.png'), '合同_骑缝章.pdf');
  assert.match(outputName('合同', { template: '{name}_已盖章_{date}' }, 1, '章.png'), /^合同_已盖章_\d{8}\.pdf$/);
  assert.equal(outputName('合同', { template: '{name}/{seal}_{index}' }, 2, 'C:\\x\\公章.png'), '合同_公章_2.pdf');
  assert.equal(outputName('合同', { template: '{bad}', suffix: '_骑缝章' }, 1, ''), '合同_骑缝章.pdf');
  assert.equal(outputName('a:b', { suffix: '_x' }, 1, ''), 'a_b_x.pdf');
});

async function makeSourcePdf(rotations) {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (let i = 0; i < rotations.length; i++) {
    const page = doc.addPage([595, 842]);
    page.drawText(`Page ${i + 1}`, { x: 50, y: 780, size: 12, font, color: rgb(0, 0, 0) });
    if (rotations[i]) page.setRotation(degrees(rotations[i]));
  }
  return await doc.save();
}

test('stampPdf 生成样例供 Python 渲染核对', async () => {
  const outDir = path.join(root, '.tmp/pwa-test');
  fs.mkdirSync(outDir, { recursive: true });
  const deps = {
    PDFLib,
    sealSize: { w: 160, h: 160 },
    async getStrips(n) {
      return Array.from({ length: n }, (_, i) =>
        new Uint8Array(fs.readFileSync(path.join(root, `tests/fixtures/strips/n${n}/${i}.png`))));
    },
  };
  const cases = {
    A: {
      src: [0, 0, 0, 0, 0],
      cfg: { side: 'right', size: 40, margin: 0, pos: 0.5, group: 0 },
    },
    B: {
      src: [0, 90, 180, 270, 0],
      cfg: { side: 'left', size: 35, margin: 5, pos: 0.35, group: 2, reverse: true, duplex: true },
    },
    C: {
      src: [0, 0, 0, 0, 0],
      cfg: { side: 'right', size: 40, margin: 2, pos: 0.5, pages: '1-3,5', duplex: true },
    },
  };
  for (const [key, { src, cfg }] of Object.entries(cases)) {
    const srcBytes = await makeSourcePdf(src);
    fs.writeFileSync(path.join(outDir, `src_${key}.pdf`), srcBytes);
    const progress = [];
    const out = await stampPdf(srcBytes, cfg, deps, { onProgress: (d, t) => progress.push([d, t]) });
    assert.ok(progress.length > 0);
    fs.writeFileSync(path.join(outDir, `out_${key}.pdf`), out);
    const check = await PDFDocument.load(out);
    assert.equal(check.getPageCount(), src.length);
  }
  // 单页签章/签名：不盖骑缝章，只按位置贴图（含旋转页、同页多枚）
  const srcD = await makeSourcePdf([0, 90, 180, 270]);
  fs.writeFileSync(path.join(outDir, 'src_D.pdf'), srcD);
  const placements = [
    { page: 0, x: 0.3, y: 0.3, width: 40 },
    { page: 0, x: 0.7, y: 0.65, width: 25 },
    { page: 1, x: 0.5, y: 0.5, width: 50 },
    { page: 2, x: 0.7, y: 0.7, width: 30 },
    { page: 3, x: 0.2, y: 0.8, width: 45 },
  ].map((p) => ({ ...p, png: sealBytes, w: 160, h: 160 }));
  const outD = await stampPdf(srcD, { placements }, { PDFLib });
  fs.writeFileSync(path.join(outDir, 'out_D.pdf'), outD);
  assert.equal((await PDFDocument.load(outD)).getPageCount(), 4);
  // 加密 PDF 友好报错
  const encBytes = new Uint8Array(fs.readFileSync(path.join(root, 'tests/fixtures/encrypted.pdf')));
  await assert.rejects(() => stampPdf(encBytes, {}, deps), /加密 PDF/);
});
