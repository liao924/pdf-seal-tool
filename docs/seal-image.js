// 印章图片处理（浏览器 Canvas）：与 seal_pdf.py 的 prepare_seal 等逻辑保持一致。
import { stripEdges } from './seal-core.js';

export const SEAL_RED = [186, 32, 27];

function ramp(v, low, high, out = 255) {
  if (high <= low) return v >= high ? out : 0;
  return Math.max(0, Math.min(out, Math.round((v - low) * out / (high - low))));
}

function newCanvas(w, h) {
  const c = document.createElement('canvas');
  c.width = Math.max(1, w);
  c.height = Math.max(1, h);
  return c;
}

export function loadImage(blob) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('无法读取图片')); };
    img.src = url;
  });
}

function toImageData(canvas) {
  return canvas.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, canvas.width, canvas.height);
}

function alphaRange(data) {
  let min = 255, max = 0;
  for (let i = 3; i < data.length; i += 4) {
    const a = data[i];
    if (a < min) min = a;
    if (a > max) max = a;
  }
  return [min, max];
}

export function hasTransparency(data) {
  return alphaRange(data)[0] < 250;
}

export function removeWhiteBackground(data, threshold = 236, dark = 200) {
  const d = data.data;
  for (let i = 0; i < d.length; i += 4) {
    const gray = Math.round((d[i] * 299 + d[i + 1] * 587 + d[i + 2] * 114) / 1000);
    const a = ramp(255 - gray, 255 - threshold, 255 - dark);
    d[i + 3] = Math.round(a * d[i + 3] / 255);
  }
}

export function keepRedOnly(data, threshold = 45) {
  const d = data.data;
  const hi = Math.max(16, threshold * 2);
  for (let i = 0; i < d.length; i += 4) {
    const diff = Math.max(0, d[i] - Math.max(d[i + 1], d[i + 2]));
    const a = ramp(diff, 8, hi);
    d[i] = SEAL_RED[0];
    d[i + 1] = SEAL_RED[1];
    d[i + 2] = SEAL_RED[2];
    d[i + 3] = Math.round(a * d[i + 3] / 255);
  }
}

/** 裁掉四周透明/近白空白；全透明或无可裁时返回原 canvas。 */
export function trimSeal(canvas, threshold = 245) {
  const w = canvas.width, h = canvas.height;
  const data = toImageData(canvas);
  const d = data.data;
  let minX = w, minY = h, maxX = -1, maxY = -1;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (d[(y * w + x) * 4 + 3] > 0) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < 0) return canvas;
  const full = minX === 0 && minY === 0 && maxX === w - 1 && maxY === h - 1;
  if (full && alphaRange(data)[0] >= 250) {
    // 完全不透明的白底图：按近白区域找内容边界
    minX = w; minY = h; maxX = -1; maxY = -1;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const i = (y * w + x) * 4;
        const gray = Math.round((d[i] * 299 + d[i + 1] * 587 + d[i + 2] * 114) / 1000);
        if (gray < threshold) {
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }
    if (maxX < 0) return canvas;
  }
  if (minX === 0 && minY === 0 && maxX === w - 1 && maxY === h - 1) return canvas;
  const out = newCanvas(maxX - minX + 1, maxY - minY + 1);
  out.getContext('2d').drawImage(canvas, minX, minY, out.width, out.height, 0, 0, out.width, out.height);
  return out;
}

/**
 * 处理印章图片，返回 RGBA canvas。
 * opts: { mode: 'auto'|'white'|'red'|'none', threshold, trim, opacity }
 */
export function prepareSeal(img, opts = {}) {
  const mode = opts.mode || 'auto';
  const threshold = opts.threshold ?? 236;
  const canvas = newCanvas(img.naturalWidth || img.width, img.naturalHeight || img.height);
  canvas.getContext('2d').drawImage(img, 0, 0);
  if (mode !== 'none') {
    const data = toImageData(canvas);
    if (mode === 'red') {
      keepRedOnly(data);
    } else if (!hasTransparency(data)) {
      removeWhiteBackground(data, threshold);
    } else {
      return finish(canvas, opts);
    }
    canvas.getContext('2d').putImageData(data, 0, 0);
  }
  return finish(canvas, opts);
}

function finish(canvas, opts) {
  let out = opts.trim ? trimSeal(canvas) : canvas;
  const opacity = opts.opacity ?? 1;
  if (opacity < 1) {
    const data = toImageData(out);
    const d = data.data;
    for (let i = 3; i < d.length; i += 4) d[i] = Math.trunc(d[i] * opacity);
    out.getContext('2d').putImageData(data, 0, 0);
  }
  return out;
}

// 签名字体：内置 3 款开源手写体（OFL，见 fonts/OFL-*.txt），外加系统行楷/楷体
export const SIGN_FONTS = [
  { key: 'zhimangxing', label: '行书（志莽行书）', face: 'PDFSignZM', url: './fonts/ZhiMangXing-Regular.woff2',
    family: '"PDFSignZM","STXingkai","华文行楷","KaiTi","楷体",cursive,serif' },
  { key: 'longcang', label: '草书（龙藏体）', face: 'PDFSignLC', url: './fonts/LongCang-Regular.woff2',
    family: '"PDFSignLC","STXingkai","华文行楷","KaiTi","楷体",cursive,serif' },
  { key: 'mashanzheng', label: '毛笔楷书（马善政）', face: 'PDFSignMS', url: './fonts/MaShanZheng-Regular.woff2',
    family: '"PDFSignMS","STKaiti","楷体","KaiTi",cursive,serif' },
  { key: 'xingkai', label: '系统行楷', family: '"STXingkai","华文行楷","Kaiti SC","KaiTi","楷体",cursive,serif' },
  { key: 'kaiti', label: '系统楷体', family: '"STKaiti","华文楷体","KaiTi","楷体","Kaiti SC",cursive,serif' },
];
const signFontCache = new Map();

/** 懒加载内置签名字体；首次加载后被 Service Worker 缓存，离线也能用。 */
export function loadSignFont(key) {
  const f = SIGN_FONTS.find((x) => x.key === key);
  if (!f || !f.url) return Promise.resolve();
  if (!signFontCache.has(key)) {
    const p = (async () => {
      const face = new FontFace(f.face, `url("${f.url}")`);
      await face.load();
      document.fonts.add(face);
    })();
    signFontCache.set(key, p);
    p.catch(() => signFontCache.delete(key));
  }
  return signFontCache.get(key);
}

function signFontStack(key) {
  return (SIGN_FONTS.find((x) => x.key === key) || SIGN_FONTS[0]).family;
}

/** 把姓名渲染成透明背景的手写体签名 canvas。 */
export function makeTextSignature(text, fontKey) {
  const name = String(text || '').trim();
  if (!name) throw new Error('请输入姓名');
  if ([...name].length > 20) throw new Error('签名内容不能超过 20 个字');
  const px = 120;
  const family = signFontStack(fontKey);
  const measure = newCanvas(10, 10).getContext('2d');
  measure.font = `${px}px ${family}`;
  const w = Math.ceil(measure.measureText(name).width) + Math.ceil(px * 0.35);
  const h = Math.ceil(px * 1.5);
  const c = newCanvas(w, Math.ceil(h));
  const ctx = c.getContext('2d');
  ctx.font = `${px}px ${family}`;
  ctx.fillStyle = 'rgb(25,25,25)';
  ctx.textBaseline = 'middle';
  ctx.fillText(name, Math.ceil(px * 0.15), h / 2);
  return trimSeal(c);
}

function canvasToPng(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob(async (blob) => {
      if (!blob) return reject(new Error('导出印章分条失败'));
      resolve(new Uint8Array(await blob.arrayBuffer()));
    }, 'image/png');
  });
}

/** 把准备好的印章 canvas 按页数切条，返回带缓存的 deps.getStrips(n)。 */
export function createStripProvider(sealCanvas) {
  const cache = new Map();
  const w = sealCanvas.width, h = sealCanvas.height;
  return {
    sealSize: { w, h },
    async getStrips(n) {
      if (cache.has(n)) return cache.get(n);
      if (n > w) console.warn(`页数 ${n} 大于印章像素宽度 ${w}，部分窄条会重叠`);
      const edges = stripEdges(w, n);
      const strips = [];
      for (let i = 0; i < n; i++) {
        let a = edges[i], b = edges[i + 1];
        if (b <= a) { a = Math.min(a, w - 1); b = Math.min(a + 1, w); }
        const c = newCanvas(b - a, h);
        c.getContext('2d').drawImage(sealCanvas, a, 0, b - a, h, 0, 0, b - a, h);
        strips.push(await canvasToPng(c));
      }
      cache.set(n, strips);
      return strips;
    },
  };
}
