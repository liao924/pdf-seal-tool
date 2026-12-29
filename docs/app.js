import { stampPdf, outputName } from './seal-core.js';
import { loadImage, prepareSeal, createStripProvider } from './seal-image.js';

const $ = (id) => document.getElementById(id);
const SETTINGS_KEY = 'pdf-seal-web-settings-v1';
const SETTING_FIELDS = ['side', 'size', 'margin', 'pos', 'group', 'opacity', 'pages', 'duplex', 'reverse', 'bgMode', 'trim'];

let pdfFiles = [];
let sealFile = null;
let running = false;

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

async function run() {
  if (running) return;
  if (!pdfFiles.length) { setStatus('请先选择 PDF 文件'); return; }
  if (!sealFile) { setStatus('请先选择印章图片'); return; }
  const cfg = readCfg();
  running = true;
  $('runBtn').disabled = true;
  $('results').textContent = '';
  setProgress(0);
  try {
    let sealCanvas;
    try {
      const img = await loadImage(sealFile);
      sealCanvas = prepareSeal(img, {
        mode: $('bgMode').value,
        trim: $('trim').checked,
        opacity: cfg.opacity,
        threshold: 236,
      });
    } catch (e) {
      setStatus(`印章图片处理失败：${e.message || e}`);
      return;
    }
    if (sealCanvas.width < 2 || sealCanvas.height < 2) {
      setStatus('印章图片处理失败：裁切后内容为空，请关闭“自动裁掉空白”后重试');
      return;
    }
    const provider = createStripProvider(sealCanvas);
    const deps = { PDFLib: window.PDFLib, sealSize: provider.sealSize, getStrips: provider.getStrips };
    const count = pdfFiles.length;
    let ok = 0;
    for (let i = 0; i < count; i++) {
      const f = pdfFiles[i];
      setStatus(`正在处理 ${i + 1}/${count}：${f.name}`);
      try {
        const bytes = new Uint8Array(await f.arrayBuffer());
        const out = await stampPdf(bytes, cfg, deps, {
          onProgress: (done, total) => {
            setProgress((i + done / total) / count);
            setStatus(`正在处理 ${i + 1}/${count}：${f.name}（${done}/${total} 页）`);
          },
        });
        const name = outputName(stemOf(f.name), cfg, i + 1, sealFile.name);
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

$('pdfInput').addEventListener('change', (e) => {
  pdfFiles = [...e.target.files].filter((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf');
  $('fileList').textContent = pdfFiles.length
    ? `已选 ${pdfFiles.length} 份：${pdfFiles.map((f) => f.name).join('、')}`
    : '未选择文件';
});

$('sealInput').addEventListener('change', (e) => {
  sealFile = e.target.files[0] || null;
  $('sealInfo').textContent = sealFile ? `已选印章：${sealFile.name}` : '未选择印章';
});

document.querySelector('main').addEventListener('input', saveSettings);
document.querySelector('main').addEventListener('change', saveSettings);
$('runBtn').addEventListener('click', run);

loadSettings();

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  });
}
