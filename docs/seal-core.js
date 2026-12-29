// 骑缝章核心逻辑（纯 JS，无 DOM 依赖）：与 seal_pdf.py 的算法保持一致。
export const MM = 72.0 / 25.4;

export const DEFAULT_CONFIG = {
  side: 'right',
  size: 40,
  margin: 0,
  pos: 0.5,
  group: 0,
  reverse: false,
  opacity: 1,
  suffix: '_骑缝章',
  template: '',
  pages: '',
  duplex: false,
};

/** 解析页码范围，返回排序去重后的 0 起始页索引；空白表示全部页。 */
export function parsePages(spec, total) {
  if (!spec || ['', 'all', '全部', '*'].includes(String(spec).trim().toLowerCase())) {
    return Array.from({ length: total }, (_, i) => i);
  }
  let text = String(spec).trim();
  for (const ch of ['，', '、', '；', ';', ' ', '\t']) text = text.split(ch).join(',');
  const chosen = new Set();
  for (const raw of text.split(',')) {
    const part = raw.trim();
    if (!part) continue;
    const m = part.match(/^(\d*)\s*[-~—至]\s*(\d*)$/);
    if (m) {
      if (!m[1] && !m[2]) throw new Error(`无法识别的页码：${part}`);
      const a = m[1] ? parseInt(m[1], 10) : 1;
      const b = m[2] ? parseInt(m[2], 10) : total;
      if (a < 1 || b < 1) throw new Error(`页码从 1 开始：${part}`);
      if (a > b) throw new Error(`起始页大于结束页：${part}`);
      for (let p = a - 1; p < Math.min(total, b); p++) chosen.add(p);
    } else if (/^\d+$/.test(part)) {
      const n = parseInt(part, 10);
      if (n < 1) throw new Error(`页码从 1 开始：${part}`);
      if (n <= total) chosen.add(n - 1);
    } else {
      throw new Error(`无法识别的页码：${part}`);
    }
  }
  return [...chosen].sort((x, y) => x - y);
}

/** 按 group 把要盖章的页分组；pages 为 null 时使用全部页。 */
export function pageGroups(total, group, pages = null) {
  const order = pages === null ? Array.from({ length: total }, (_, i) => i) : [...pages];
  if (!order.length) return [];
  if (group && group > 0) {
    const out = [];
    for (let i = 0; i < order.length; i += group) out.push(order.slice(i, i + group));
    return out;
  }
  return [order];
}

/** 该页（0 起始页号）实际使用的页边；双面打印时偶数页换到对侧。 */
export function pageSide(cfg, pno) {
  if (cfg.duplex && pno % 2 === 1) return cfg.side === 'right' ? 'left' : 'right';
  return cfg.side;
}

/** 页面视觉尺寸：/Rotate 90/270 时宽高互换。 */
export function visualSize(W, H, rotation) {
  const rot = ((rotation % 360) + 360) % 360;
  return rot === 90 || rot === 270 ? { width: H, height: W } : { width: W, height: H };
}

/**
 * 计算某页印章条在“视觉坐标”（左上角原点、y 向下）中的矩形。
 * page: { width, height, rotation }，rotation 为 PDF /Rotate（顺时针显示）。
 */
export function planPlacement(cfg, page, pno, nStrips, imgW, imgH) {
  const { width: Vw, height: Vh } = visualSize(page.width, page.height, page.rotation || 0);
  const sealH = cfg.size * MM;
  const sealW = sealH * imgW / imgH;
  let top = (Vh - sealH) * cfg.pos;
  top = Math.max(0, Math.min(top, Vh - sealH));
  const sw = sealW / nStrips;
  const side = pageSide(cfg, pno);
  let vx;
  if (side === 'right') {
    const xEdge = Vw - cfg.margin * MM;
    vx = xEdge - sw;
  } else {
    vx = cfg.margin * MM;
  }
  return { vx, vy: top, vw: sw, vh: sealH };
}

/**
 * 单页签章/签名：把中心点比例 (x, y) + 宽（mm）换算成视觉矩形。
 * page: { width, height, rotation }，imgW/imgH 为图片像素尺寸。
 */
export function placementRect(page, item, imgW, imgH) {
  const { width: Vw, height: Vh } = visualSize(page.width, page.height, page.rotation || 0);
  const w = item.width * MM;
  const h = w * imgH / Math.max(1, imgW);
  return { vx: Vw * item.x - w / 2, vy: Vh * item.y - h / 2, vw: w, vh: h };
}

/** 把视觉矩形换算成 pdf-lib drawImage 的参数（含旋转页）。 */
export function toDrawParams(rect, W, H, rotation) {
  const rot = ((rotation % 360) + 360) % 360;
  const { vx, vy, vw, vh } = rect;
  let x, y;
  if (rot === 0) { x = vx; y = H - vy - vh; }
  else if (rot === 90) { x = vy + vh; y = vx; }
  else if (rot === 180) { x = W - vx; y = vy + vh; }
  else if (rot === 270) { x = W - vy - vh; y = H - vx; }
  else throw new Error(`不支持的页面旋转角度：${rotation}`);
  return { x, y, width: vw, height: vh, rotate: rot };
}

/** 把印章横向切成 n 条时的像素边界（n+1 个值）。 */
export function stripEdges(w, n) {
  const edges = [];
  for (let i = 0; i <= n; i++) edges.push(Math.round(i * w / n));
  return edges;
}

/** 输出文件名（含 .pdf）：模板占位符 {name} {date} {index} {seal}。 */
export function outputName(stem, cfg, index = 1, sealName = '') {
  const tmpl = (cfg.template || '').trim() || ('{name}' + (cfg.suffix ?? '_骑缝章'));
  const d = new Date();
  const date = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`;
  const seal = String(sealName).replace(/\.[^./\\]+$/, '').split(/[\\/]/).pop();
  let built = tmpl.replace(/\{(name|date|index|seal)\}/g, (_, k) => ({ name: stem, date, index, seal }[k]));
  if (/\{(?!name\}|date\}|index\}|seal\})/.test(built)) built = stem + (cfg.suffix ?? '_骑缝章');
  built = String(built).replace(/[\\/:*?"<>|\r\n\t]/g, '_').replace(/^[ .]+|[ .]+$/g, '') || 'output';
  if (!built.toLowerCase().endsWith('.pdf')) built += '.pdf';
  return built;
}

/**
 * 给 PDF 字节盖章，返回新的 PDF 字节。
 * deps: { PDFLib, sealSize, getStrips(n) -> Promise<Uint8Array[]> }（PNG 字节，按页分成 n 条）；
 * 只贴单页签章/签名时可省略 getStrips/sealSize，改传 cfg.placements:
 *   [{ page, x, y, width(mm), png: Uint8Array, w: 像素宽, h: 像素高 }]
 */
export async function stampPdf(pdfBytes, cfg, deps, opts = {}) {
  const { PDFLib } = deps;
  const { PDFDocument, degrees } = PDFLib;
  const c = { ...DEFAULT_CONFIG, ...cfg };
  const placements = c.placements || [];
  const hasSeal = !!(deps.getStrips && (deps.sealSize || deps.getSealSize));
  let doc;
  try {
    doc = await PDFDocument.load(pdfBytes, { updateMetadata: false });
  } catch (e) {
    if (e && (e.name === 'EncryptedPDFError' || /encrypt/i.test(String(e.message)))) {
      throw new Error('加密 PDF 暂不支持，请先解密后再处理');
    }
    throw e;
  }
  const pages = hasSeal ? parsePages(c.pages, doc.getPageCount()) : [];
  if (hasSeal && !pages.length) throw new Error('没有符合页码范围的页面');
  if (!hasSeal && !placements.length) throw new Error('没有可盖章的内容');
  const pageCount = doc.getPageCount();
  const total = pages.length + placements.length;
  let done = 0;
  if (opts.onProgress) opts.onProgress(0, total);
  if (hasSeal) {
    const { w: imgW, h: imgH } = deps.sealSize || await deps.getSealSize();
    for (const group of pageGroups(pageCount, c.group, pages)) {
      const n = group.length;
      let strips = await deps.getStrips(n);
      if (c.reverse) strips = [...strips].reverse();
      for (let i = 0; i < n; i++) {
        if (opts.shouldStop && opts.shouldStop()) throw new Error('已取消');
        const pno = group[i];
        const page = doc.getPage(pno);
        const { width: W, height: H } = page.getSize();
        const rotation = page.getRotation().angle;
        const rect = planPlacement(c, { width: W, height: H, rotation }, pno, n, imgW, imgH);
        const params = toDrawParams(rect, W, H, rotation);
        const png = await doc.embedPng(strips[i]);
        page.drawImage(png, { ...params, rotate: degrees(params.rotate) });
        done++;
        if (opts.onProgress) opts.onProgress(done, total);
      }
    }
  }
  for (const item of placements) {
    if (item.page < 0 || item.page >= pageCount || !item.png) continue;
    if (opts.shouldStop && opts.shouldStop()) throw new Error('已取消');
    const page = doc.getPage(item.page);
    const { width: W, height: H } = page.getSize();
    const rotation = page.getRotation().angle;
    const rect = placementRect({ width: W, height: H, rotation }, item, item.w, item.h);
    const params = toDrawParams(rect, W, H, rotation);
    const png = await doc.embedPng(item.png);
    page.drawImage(png, { ...params, rotate: degrees(params.rotate) });
    done++;
    if (opts.onProgress) opts.onProgress(done, total);
  }
  return await doc.save();
}
