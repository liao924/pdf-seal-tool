import {
  stampPdf, outputName, MM, parsePages, pageGroups, planPlacement, stripEdges,
} from './seal-core.js';
import {
  loadImage, prepareSeal, createStripProvider, trimSeal, makeTextSignature,
  SIGN_FONTS, loadSignFont,
} from './seal-image.js';

const $ = (id) => document.getElementById(id);
const SETTINGS_KEY = 'pdf-seal-web-settings-v1';
const SETTING_FIELDS = ['side', 'size', 'margin', 'pos', 'group', 'opacity', 'pages', 'duplex', 'reverse', 'bgMode', 'trim'];

let pdfFiles = [];
let sealFile = null;
let running = false;

// 单页签章 / 签名状态（位置对所有选中的 PDF 生效）
let placements = [];
let selectedId = null;
let nextPlacementId = 1;
let activeTool = null;        // 'seal' | 'sign' | null
let signSource = 'pad';       // 'pad' | 'type'
let activeSealData = null;    // { url, w, h }
let activeSignData = null;    // { url, w, h }
let pdfjsLib = null;
const preview = {
  pdfDoc: null, pageNum: 1, pageCount: 0, Vw: 0, Vh: 0,
  loadToken: 0, renderToken: 0,
};

function setStatus(text) { $('status').textContent = text; }

function saveSettings() {
  const data = {};
  for (const id of SETTING_FIELDS) {
    const el = $(id);
    data[id] = el.type === 'checkbox' ? el.checked : el.value;
  }
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(data)); } catch {}
}

function loadSettings() {
  let data;
  try { data = JSON.parse(localStorage.getItem(SETTINGS_KEY) || 'null'); } catch { data = null; }
  if (!data) return;
  for (const id of SETTING_FIELDS) {
    const el = $(id);
    if (!(id in data)) continue;
    if (el.type === 'checkbox') el.checked = !!data[id];
    else if (data[id] !== null && data[id] !== undefined) el.value = data[id];
  }
}

function numValue(id, def, min, max) {
  let v = parseFloat($(id).value);
  if (!Number.isFinite(v)) v = def;
  return Math.min(max, Math.max(min, v));
}

function readCfg() {
  return {
    side: $('side').value === 'left' ? 'left' : 'right',
    size: numValue('size', 40, 1, 500),
    margin: numValue('margin', 0, 0, 200),
    pos: numValue('pos', 50, 0, 100) / 100,
    group: Math.max(0, Math.trunc(numValue('group', 0, 0, 100000))),
    opacity: numValue('opacity', 100, 1, 100) / 100,
    pages: $('pages').value.trim(),
    duplex: $('duplex').checked,
    reverse: $('reverse').checked,
    template: '',
  };
}

function setProgress(fraction) {
  const bar = $('bar');
  bar.hidden = false;
  bar.firstElementChild.style.width = `${Math.round(Math.max(0, Math.min(1, fraction)) * 100)}%`;
}

function addError(fileName, err) {
  const li = document.createElement('li');
  const name = document.createElement('div');
  name.className = 'name';
  name.textContent = fileName;
  const msg = document.createElement('div');
  msg.className = 'err';
  msg.textContent = `失败：${err && err.message ? err.message : String(err)}`;
  li.append(name, msg);
  $('results').append(li);
}

function addResult(name, blob) {
  const li = document.createElement('li');
  const title = document.createElement('div');
  title.className = 'name';
  title.textContent = `${name}（${Math.max(1, Math.round(blob.size / 1024))} KB）`;
  const actions = document.createElement('div');
  actions.className = 'actions';

  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.textContent = '保存 PDF';
  actions.append(link);

  const file = new File([blob], name, { type: 'application/pdf' });
  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '分享 / 存到…';
    btn.addEventListener('click', () => {
      navigator.share({ files: [file], title: name }).catch((e) => {
        if (e && e.name !== 'AbortError') setStatus(`分享失败：${e.message || e}`);
      });
    });
    actions.append(btn);
  }
  li.append(title, actions);
  $('results').append(li);
}

function stemOf(fileName) {
  return fileName.replace(/\.[^./\\]+$/, '');
}

async function processedSealCanvas() {
  const cfg = readCfg();
  const img = await loadImage(sealFile);
  const canvas = prepareSeal(img, {
    mode: $('bgMode').value,
    trim: $('trim').checked,
    opacity: cfg.opacity,
    threshold: 236,
  });
  if (canvas.width < 2 || canvas.height < 2) {
    setStatus('印章图片处理失败：裁切后内容为空，请关闭“自动裁掉空白”后重试');
    return null;
  }
  return canvas;
}

function canvasData(canvas) {
  return { url: canvas.toDataURL('image/png'), w: canvas.width, h: canvas.height };
}

function dataUrlBytes(url) {
  const bin = atob(url.slice(url.indexOf(',') + 1));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function run() {
  if (running) return;
  if (!pdfFiles.length) { setStatus('请先选择 PDF 文件'); return; }
  if (!sealFile && !placements.length) { setStatus('请先选择印章图片，或在预览中放置签章/签名'); return; }
  const cfg = readCfg();
  const outCfg = sealFile ? cfg : { ...cfg, suffix: '_已签章' };
  running = true;
  $('runBtn').disabled = true;
  $('results').textContent = '';
  setProgress(0);
  try {
    let deps = { PDFLib: window.PDFLib };
    if (sealFile) {
      let sealCanvas;
      try {
        sealCanvas = await processedSealCanvas();
      } catch (e) {
        setStatus(`印章图片处理失败：${e.message || e}`);
        return;
      }
      if (!sealCanvas) return;
      const provider = createStripProvider(sealCanvas);
      deps = { PDFLib: window.PDFLib, sealSize: provider.sealSize, getStrips: provider.getStrips };
    }
    const cfgWithPlaces = {
      ...outCfg,
      placements: placements.map((p) => ({
        page: p.page, x: p.x, y: p.y, width: p.width,
        png: dataUrlBytes(p.url), w: p.w, h: p.h,
      })),
    };
    const count = pdfFiles.length;
    let ok = 0;
    for (let i = 0; i < count; i++) {
      const f = pdfFiles[i];
      setStatus(`正在处理 ${i + 1}/${count}：${f.name}`);
      try {
        const bytes = new Uint8Array(await f.arrayBuffer());
        const out = await stampPdf(bytes, cfgWithPlaces, deps, {
          onProgress: (done, total) => {
            setProgress((i + done / Math.max(1, total)) / count);
            setStatus(`正在处理 ${i + 1}/${count}：${f.name}（${done}/${total}）`);
          },
        });
        const name = outputName(stemOf(f.name), outCfg, i + 1, sealFile ? sealFile.name : '');
        addResult(name, new Blob([out], { type: 'application/pdf' }));
        ok++;
      } catch (e) {
        addError(f.name, e);
      }
    }
    setProgress(1);
    setStatus(`完成 ${ok}/${count} 份，结果保存在浏览器下载目录`);
  } finally {
    running = false;
    $('runBtn').disabled = false;
  }
}

// ---------------- 预览与单页签章/签名 ----------------

async function getPdfjs() {
  if (!pdfjsLib) {
    pdfjsLib = await import('./vendor/pdf.min.mjs');
    pdfjsLib.GlobalWorkerOptions.workerSrc = './vendor/pdf.worker.min.mjs';
  }
  return pdfjsLib;
}

async function ensurePreview() {
  if (!pdfFiles.length) {
    $('previewCard').hidden = true;
    if (preview.pdfDoc) {
      try { preview.pdfDoc.destroy(); } catch {}
      preview.pdfDoc = null;
    }
    preview.pageCount = 0;
    preview.pageNum = 1;
    return;
  }
  $('previewCard').hidden = false;
  const token = ++preview.loadToken;
  $('previewMsg').textContent = '正在加载预览…';
  $('previewMsg').hidden = false;
  $('previewWrap').hidden = true;
  try {
    const pdfjs = await getPdfjs();
    const bytes = new Uint8Array(await pdfFiles[0].arrayBuffer());
    const doc = await pdfjs.getDocument({ data: bytes }).promise;
    if (token !== preview.loadToken) {
      try { doc.destroy(); } catch {}
      return;
    }
    if (preview.pdfDoc) {
      try { preview.pdfDoc.destroy(); } catch {}
    }
    preview.pdfDoc = doc;
    preview.pageCount = doc.numPages;
    preview.pageNum = Math.min(Math.max(1, preview.pageNum), doc.numPages);
    await renderPreviewPage();
  } catch (e) {
    if (token !== preview.loadToken) return;
    $('previewMsg').textContent = `预览失败：${e && e.message ? e.message : e}`;
  }
}

async function renderPreviewPage() {
  if (!preview.pdfDoc) return;
  const token = ++preview.renderToken;
  $('pageInfo').textContent = `第 ${preview.pageNum} / ${preview.pageCount} 页`;
  $('prevPage').disabled = preview.pageNum <= 1;
  $('nextPage').disabled = preview.pageNum >= preview.pageCount;
  try {
    const page = await preview.pdfDoc.getPage(preview.pageNum);
    if (token !== preview.renderToken) return;
    const base = page.getViewport({ scale: 1 });
    preview.Vw = base.width;
    preview.Vh = base.height;
    let avail = Math.max(160, Math.min($('previewCard').clientWidth - 26, 520));
    if (window.innerWidth >= 960) {
      // 电脑宽屏：放大预览，但保证整页在窗口内可见
      avail = Math.min(Math.max(avail, Math.min($('previewCard').clientWidth - 30, 760)),
        Math.max(240, window.innerHeight - 230) * (base.width / base.height));
    }
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const vp = page.getViewport({ scale: (avail * dpr) / base.width });
    const canvas = $('previewCanvas');
    canvas.width = Math.round(vp.width);
    canvas.height = Math.round(vp.height);
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    await page.render({ canvasContext: ctx, viewport: vp }).promise;
    if (token !== preview.renderToken) return;
    const wrap = $('previewWrap');
    wrap.style.width = `${avail}px`;
    wrap.hidden = false;
    $('previewMsg').hidden = true;
    renderOverlay();
  } catch (e) {
    if (token !== preview.renderToken) return;
    $('previewMsg').hidden = false;
    $('previewMsg').textContent = `预览失败：${e && e.message ? e.message : e}`;
  }
}

function placeItemPosition(el, p) {
  const wFrac = (p.width * MM) / preview.Vw;
  const hFrac = wFrac * (p.h / Math.max(1, p.w)) * (preview.Vw / preview.Vh);
  el.style.width = `${wFrac * 100}%`;
  el.style.left = `${(p.x - wFrac / 2) * 100}%`;
  el.style.top = `${(p.y - hFrac / 2) * 100}%`;
}

function selectedPlacement() {
  return placements.find((p) => p.id === selectedId) || null;
}

function updateProps() {
  const p = selectedPlacement();
  $('placeProps').hidden = !p;
  if (!p) return;
  $('placeLabel').textContent = `第 ${p.page + 1} 页 · ${p.kind === 'seal' ? '印章' : '签名'}`;
  if (document.activeElement !== $('placeWidth')) {
    $('placeWidth').value = String(Math.round(p.width * 10) / 10);
  }
}

function updatePlaceList() {
  if (!placements.length) {
    $('placeList').textContent = '尚未放置签章或签名';
    return;
  }
  const byPage = new Map();
  for (const p of placements) {
    if (!byPage.has(p.page)) byPage.set(p.page, { seal: 0, sign: 0 });
    byPage.get(p.page)[p.kind]++;
  }
  const parts = [...byPage.entries()].sort((a, b) => a[0] - b[0]).map(([pg, c]) => {
    const items = [c.seal ? `${c.seal} 枚印章` : '', c.sign ? `${c.sign} 个签名` : '']
      .filter(Boolean).join('、');
    return `第 ${pg + 1} 页：${items}`;
  });
  $('placeList').textContent = `已放置 ${placements.length} 项（${parts.join('；')}）`;
}

function selectPlacement(id) {
  selectedId = id;
  for (const el of document.querySelectorAll('.place-item')) {
    el.classList.toggle('sel', el.dataset.id === String(id));
  }
  updateProps();
}

function bindItemDrag(el, p) {
  el.addEventListener('pointerdown', (e) => {
    e.stopPropagation();
    e.preventDefault();
    selectPlacement(p.id);
    const rect = $('previewWrap').getBoundingClientRect();
    const sx = e.clientX, sy = e.clientY, ox = p.x, oy = p.y;
    const move = (ev) => {
      p.x = Math.max(0, Math.min(1, ox + (ev.clientX - sx) / rect.width));
      p.y = Math.max(0, Math.min(1, oy + (ev.clientY - sy) / rect.height));
      placeItemPosition(el, p);
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  });
  el.addEventListener('click', (e) => e.stopPropagation());
}

function renderOverlay() {
  const overlay = $('overlay');
  overlay.textContent = '';
  if (preview.Vw && preview.Vh) {
    for (const p of placements) {
      if (p.page !== preview.pageNum - 1) continue;
      const el = document.createElement('div');
      el.className = 'place-item' + (p.id === selectedId ? ' sel' : '');
      el.dataset.id = String(p.id);
      const img = document.createElement('img');
      img.src = p.url;
      img.alt = p.kind === 'seal' ? '印章' : '签名';
      el.append(img);
      placeItemPosition(el, p);
      bindItemDrag(el, p);
      overlay.append(el);
    }
  }
  updateProps();
  updatePlaceList();
  renderSeamOverlay();
}

// 当前页的骑缝章条（只读展示，与导出时贴的位置一致）
let seamToken = 0;
let previewSealCache = null;

async function renderSeamOverlay() {
  const token = ++seamToken;
  if (!sealFile || !preview.pdfDoc || !preview.Vw || !preview.Vh) return;
  const cfg = readCfg();
  try {
    const key = `${sealFile.name}|${sealFile.size}|${sealFile.lastModified}|${$('bgMode').value}|${$('trim').checked}|${cfg.opacity}`;
    let canvas = previewSealCache && previewSealCache.key === key ? previewSealCache.canvas : null;
    if (!canvas) {
      canvas = await processedSealCanvas();
      if (!canvas) return;
      previewSealCache = { key, canvas };
    }
    if (token !== seamToken) return;
    const pno = preview.pageNum - 1;
    const pages = parsePages(cfg.pages, preview.pageCount);
    if (!pages.includes(pno)) return;
    const group = pageGroups(preview.pageCount, cfg.group, pages).find((g) => g.includes(pno));
    if (!group) return;
    const n = group.length;
    let idx = group.indexOf(pno);
    if (cfg.reverse) idx = n - 1 - idx;
    const edges = stripEdges(canvas.width, n);
    let a = edges[idx], b = edges[idx + 1];
    if (b <= a) { a = Math.min(a, canvas.width - 1); b = Math.min(a + 1, canvas.width); }
    const c = document.createElement('canvas');
    c.width = b - a;
    c.height = canvas.height;
    c.getContext('2d').drawImage(canvas, a, 0, b - a, canvas.height, 0, 0, b - a, canvas.height);
    // 预览画布是视觉坐标（已按页面旋转渲染），这里只用到视觉宽高
    const rect = planPlacement(cfg, { width: preview.Vw, height: preview.Vh, rotation: 0 },
      pno, n, canvas.width, canvas.height);
    const el = document.createElement('div');
    el.className = 'seam-item';
    el.title = `骑缝章第 ${idx + 1}/${n} 条`;
    const img = document.createElement('img');
    img.src = c.toDataURL('image/png');
    img.alt = '骑缝章';
    el.append(img);
    el.style.left = `${(rect.vx / preview.Vw) * 100}%`;
    el.style.top = `${(rect.vy / preview.Vh) * 100}%`;
    el.style.width = `${(rect.vw / preview.Vw) * 100}%`;
    el.style.height = `${(rect.vh / preview.Vh) * 100}%`;
    $('overlay').prepend(el);
  } catch {
    // 印章图片无法预览时不影响放置与导出
  }
}

function addPlacement(kind, data, x, y, width) {
  const p = {
    id: nextPlacementId++, kind, page: preview.pageNum - 1,
    x, y, width, url: data.url, w: data.w, h: data.h,
  };
  placements.push(p);
  selectedId = p.id;
  renderOverlay();
  setStatus(kind === 'seal' ? '已放置印章，可拖动调整位置' : '已放置签名，可拖动调整位置');
}

function updateToolUi() {
  $('toolSeal').classList.toggle('active', activeTool === 'seal');
  $('toolSign').classList.toggle('active', activeTool === 'sign' && signSource === 'pad');
  $('toolType').classList.toggle('active', activeTool === 'sign' && signSource === 'type');
  $('toolHint').textContent = activeTool === 'seal' ? '在预览页上点一下放置整枚印章'
    : activeTool === 'sign' ? '在预览页上点一下放置签名'
      : '选工具后在预览页点选位置；已放置的签章可拖动';
}

function setupPad(canvas) {
  const ctx = canvas.getContext('2d');
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = '#141414';
  ctx.lineWidth = 5;
  let dirty = false;
  let last = null;
  const pos = (e) => {
    const r = canvas.getBoundingClientRect();
    return {
      x: (e.clientX - r.left) * canvas.width / r.width,
      y: (e.clientY - r.top) * canvas.height / r.height,
    };
  };
  canvas.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    try { canvas.setPointerCapture(e.pointerId); } catch {}
    dirty = true;
    last = pos(e);
    ctx.fillStyle = '#141414';
    ctx.beginPath();
    ctx.arc(last.x, last.y, 2.5, 0, Math.PI * 2);
    ctx.fill();
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!last) return;
    const p = pos(e);
    ctx.beginPath();
    ctx.moveTo(last.x, last.y);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
    last = p;
  });
  const end = () => { last = null; };
  canvas.addEventListener('pointerup', end);
  canvas.addEventListener('pointercancel', end);
  return {
    clear() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      dirty = false;
      last = null;
    },
    get dirty() { return dirty; },
  };
}

const pad = setupPad($('padCanvas'));

$('toolSeal').addEventListener('click', async () => {
  if (activeTool === 'seal') {
    activeTool = null;
    updateToolUi();
    return;
  }
  if (!sealFile) { setStatus('请先选择印章图片'); return; }
  try {
    const canvas = await processedSealCanvas();
    if (!canvas) return;
    activeSealData = canvasData(canvas);
    activeTool = 'seal';
    updateToolUi();
    setStatus('点击预览页上的位置放置整枚印章（再点按钮取消）');
  } catch (e) {
    setStatus(`印章图片处理失败：${e.message || e}`);
  }
});

$('toolSign').addEventListener('click', () => {
  if (activeTool === 'sign' && signSource === 'pad') {
    activeTool = null;
    updateToolUi();
    return;
  }
  pad.clear();
  $('signPad').showModal();
});

for (const f of SIGN_FONTS) {
  const o = document.createElement('option');
  o.value = f.key;
  o.textContent = f.label;
  $('signFont').append(o);
}

let signPreviewToken = 0;

async function refreshSignPreview() {
  const name = $('signName').value.trim();
  const key = $('signFont').value;
  const token = ++signPreviewToken;
  const c = $('signPreview');
  if (!name) { c.hidden = true; return; }
  try { await loadSignFont(key); } catch { /* 字体加载失败时退回系统字体 */ }
  if (token !== signPreviewToken) return;
  try {
    const canvas = makeTextSignature(name, key);
    c.width = canvas.width;
    c.height = canvas.height;
    const ctx = c.getContext('2d');
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.drawImage(canvas, 0, 0);
    c.hidden = false;
  } catch {
    c.hidden = true;
  }
}

$('toolType').addEventListener('click', () => {
  $('signTypeRow').hidden = !$('signTypeRow').hidden;
  if (!$('signTypeRow').hidden) {
    $('signName').focus();
    refreshSignPreview();
  }
});

$('signName').addEventListener('input', refreshSignPreview);
$('signFont').addEventListener('change', refreshSignPreview);

$('signGenBtn').addEventListener('click', async () => {
  try {
    const key = $('signFont').value;
    try { await loadSignFont(key); } catch { /* 退回到系统字体 */ }
    const canvas = makeTextSignature($('signName').value, key);
    activeSignData = canvasData(canvas);
    signSource = 'type';
    activeTool = 'sign';
    $('signTypeRow').hidden = true;
    updateToolUi();
    setStatus('签名已生成：点击预览页上的位置放置');
  } catch (e) {
    setStatus(e.message || String(e));
  }
});

$('padClear').addEventListener('click', () => pad.clear());
$('padCancel').addEventListener('click', () => $('signPad').close());
$('padOk').addEventListener('click', () => {
  if (!pad.dirty) { setStatus('请先书写签名'); return; }
  const canvas = trimSeal($('padCanvas'));
  if (canvas.width < 2 || canvas.height < 2) { setStatus('签名内容为空，请重新书写'); return; }
  activeSignData = canvasData(canvas);
  signSource = 'pad';
  activeTool = 'sign';
  $('signPad').close();
  updateToolUi();
  setStatus('签名已就绪：点击预览页上的位置放置');
});

$('previewWrap').addEventListener('click', (e) => {
  if (!activeTool) {
    selectPlacement(null);
    return;
  }
  if (!preview.Vw || !preview.Vh) return;
  const rect = $('previewWrap').getBoundingClientRect();
  const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
  if (activeTool === 'seal') {
    if (!activeSealData) { setStatus('请先选择印章图片'); return; }
    addPlacement('seal', activeSealData, x, y, readCfg().size);
  } else if (activeTool === 'sign') {
    if (!activeSignData) { setStatus('请先手写或生成签名'); return; }
    addPlacement('sign', activeSignData, x, y, 45);
  }
});

$('placeWidth').addEventListener('change', () => {
  const p = selectedPlacement();
  if (!p) return;
  const v = parseFloat($('placeWidth').value);
  if (Number.isFinite(v) && v >= 5 && v <= 400) {
    p.width = v;
    renderOverlay();
  } else {
    updateProps();
  }
});

$('placeDelete').addEventListener('click', () => {
  placements = placements.filter((p) => p.id !== selectedId);
  selectedId = null;
  renderOverlay();
});

$('prevPage').addEventListener('click', () => {
  if (preview.pageNum > 1) {
    preview.pageNum--;
    renderPreviewPage();
  }
});

$('nextPage').addEventListener('click', () => {
  if (preview.pageNum < preview.pageCount) {
    preview.pageNum++;
    renderPreviewPage();
  }
});

let resizeTimer = null;
window.addEventListener('resize', () => {
  if (!preview.pdfDoc) return;
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(renderPreviewPage, 200);
});

$('pdfInput').addEventListener('change', (e) => {
  pdfFiles = [...e.target.files].filter((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf');
  $('fileList').textContent = pdfFiles.length
    ? `已选 ${pdfFiles.length} 份：${pdfFiles.map((f) => f.name).join('、')}`
    : '未选择文件';
  preview.pageNum = 1;
  ensurePreview();
});

$('sealInput').addEventListener('change', (e) => {
  sealFile = e.target.files[0] || null;
  $('sealInfo').textContent = sealFile ? `已选印章：${sealFile.name}` : '未选择印章';
  if (!sealFile && activeTool === 'seal') {
    activeTool = null;
    updateToolUi();
  }
  if (preview.pdfDoc) renderOverlay();
});

const SEAM_FIELDS = ['side', 'size', 'margin', 'pos', 'group', 'opacity', 'pages', 'duplex', 'reverse', 'bgMode', 'trim'];
function onSettingsChange(e) {
  saveSettings();
  if (preview.pdfDoc && SEAM_FIELDS.includes(e.target.id)) renderOverlay();
}
document.querySelector('main').addEventListener('input', onSettingsChange);
document.querySelector('main').addEventListener('change', onSettingsChange);
$('runBtn').addEventListener('click', run);

loadSettings();
updatePlaceList();
updateToolUi();

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  });
}
