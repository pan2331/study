/* 知页 · 前台交互 */

const DIMS = ['stage', 'grade', 'subject', 'volume', 'version', 'unit'];
const DIM_LABELS = {
  stage: '学段', grade: '年级', subject: '学科',
  volume: '册次', version: '版本', unit: '单元',
};
const ROWS = [
  { tone: 'rose', dims: ['stage'] },
  { tone: 'rose', dims: ['grade'] },
  { tone: 'amber', dims: ['subject'] },
  { tone: 'mint', dims: ['version'] },
  { tone: 'mint', dims: ['volume'] },
  { tone: 'violet', dims: ['unit'] },
];
const EXT_COLOR = {
  PDF: '#E63946', DOC: '#1C7ED6', DOCX: '#1C7ED6',
  XLS: '#0CA678', XLSX: '#0CA678', CSV: '#0CA678',
  PPT: '#E8590C', PPTX: '#E8590C',
  ZIP: '#7048E8', RAR: '#7048E8', '7Z': '#7048E8',
  TXT: '#868E96', MD: '#868E96', EPUB: '#B7791F',
};

const $ = (sel) => document.querySelector(sel);
const state = {
  stage: '', grade: '', subject: '', volume: '', version: '', unit: '',
  kind: '', q: '', sort: '', page: 1,
};
let meta = { options: {}, grades: {}, counts: { stage: {} }, site: {} };
let facets = {};
let totalPages = 1;
let currentImages = [];
let lbIndex = 0;
let searchTimer = 0;

/* ---------------- 工具 ---------------- */
function esc(str) {
  return String(str ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}
function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(n < 10240 ? 1 : 0) + ' KB';
  return (n / 1024 / 1024).toFixed(1) + ' MB';
}
function fmtNum(n) {
  return Number(n || 0).toLocaleString('zh-CN');
}
function extOf(name) {
  const m = /\.([a-zA-Z0-9]+)$/.exec(name || '');
  return m ? m[1].toUpperCase() : 'FILE';
}
function toast(msg) {
  const el = $('#toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.hidden = true; }, 2200);
}

/* ---------------- 渲染筛选 ---------------- */
function dimOptions(dim) {
  if (dim === 'grade' && state.stage) {
    const group = meta.grades[state.stage] || [];
    const extra = (meta.grades['其他'] || []).filter((x) => x && !group.includes(x));
    return [...group, ...extra];
  }
  return meta.options[dim] || [];
}

function chipHtml(dim, value, label, count) {
  const active = state[dim] === value;
  const num = count ? `<i>${count > 9999 ? '9999+' : count}</i>` : '';
  return `<button type="button" class="chip${active ? ' active' : ''}" data-dim="${dim}" data-value="${esc(value)}">${esc(label)}${num}</button>`;
}

function renderFilters() {
  const panel = $('#filterPanel');
  panel.innerHTML = ROWS.map((row) => {
    const groups = row.dims.map((dim, i) => {
      const opts = dimOptions(dim);
      const counts = facets[dim] || {};
      const total = Object.values(counts).reduce((a, b) => a + Number(b || 0), 0);
      const allLabel = dim === 'stage' ? '全部学段' : '全部' + DIM_LABELS[dim];
      const chips = [chipHtml(dim, '', allLabel, total)]
        .concat(opts.map((name) => chipHtml(dim, name, name, counts[name] || 0)))
        .join('');
      const label = i === 0
        ? `<span class="row-label">${DIM_LABELS[dim]}</span>`
        : `<span class="row-label mid">${DIM_LABELS[dim]}</span>`;
      const grow = i === row.dims.length - 1 ? ' grow' : '';
      return `${label}<div class="chips${grow}" data-group="${dim}">${chips}</div>`;
    }).join('');
    return `<div class="filter-row" data-tone="${row.tone}">${groups}</div>`;
  }).join('');
}

/* ---------------- 渲染卡片 ---------------- */
function thumbInner(item) {
  if (item.cover_url) {
    return `<img src="${esc(item.cover_url)}" alt="${esc(item.title)}" loading="lazy">`;
  }
  return `<div class="thumb-empty">
    <svg viewBox="0 0 48 48" width="40" height="40" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
      <rect x="7" y="10" width="34" height="28" rx="4"/><circle cx="17" cy="20" r="2.6"/><path d="M9 33l9-9 7 7 5-5 9 8"/>
    </svg>
  </div>`;
}

function docBadge(item) {
  const f = item.first_file || {};
  const ext = extOf(f.name);
  const color = EXT_COLOR[ext] || '#495057';
  return `<div class="doc-cover">
    <span class="doc-watermark" style="color:${color}">${esc(ext)}</span>
    <div class="doc-sheet">
      <span class="doc-ext" style="color:${color}">${esc(ext)}</span>
      <div class="doc-lines"><span></span><span></span></div>
    </div>
    <span class="badge">文档${item.file_count > 1 ? ' ' + item.file_count + ' 份' : ''}</span>
    ${item.featured ? '<span class="badge soft">精选</span>' : ''}
  </div>`;
}

function cardHtml(item) {
  const metaLine = [item.stage, item.grade, item.subject].filter(Boolean).join(' · ');
  const tail = [item.version, item.volume, item.unit].filter(Boolean).join(' · ');
  const tags = (item.tags || []).slice(0, 2)
    .map((t) => `<span class="tag">${esc(t)}</span>`).join('');
  const visual = item.kind === 'image'
    ? `<div class="thumb">${thumbInner(item)}
        <span class="badge">图集 ${item.image_count} 张</span>
        ${item.featured ? '<span class="badge soft">精选</span>' : ''}
      </div>`
    : docBadge(item);
  return `<article class="card" data-id="${item.id}" tabindex="0" role="button" aria-label="${esc(item.title)}">
    ${visual}
    <div class="card-body">
      <h3 class="card-title">${esc(item.title)}</h3>
      ${tags ? `<div class="card-tags">${tags}</div>` : ''}
      <div class="card-meta">${esc(metaLine)}</div>
      <div class="card-foot">
        <span>${esc(tail)}</span>
        <span class="views">
          <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="2.6"/></svg>
          ${fmtNum(item.views)}
        </span>
      </div>
    </div>
  </article>`;
}

function showSkeleton() {
  $('#grid').innerHTML = Array.from({ length: 8 }).map(() => `
    <div class="skeleton"><div class="sk-thumb"></div><div class="sk-line"></div><div class="sk-line short"></div><div class="sk-line" style="margin-bottom:18px"></div></div>`).join('');
  $('#empty').hidden = true;
  $('#pager').innerHTML = '';
}

function renderGrid(items) {
  const grid = $('#grid');
  if (!items.length) {
    grid.innerHTML = '';
    $('#empty .empty-title').textContent = '没有找到匹配的资料';
    $('#empty .empty-sub').textContent = '试试减少筛选条件，或换个关键词搜索';
    $('#empty').hidden = false;
    return;
  }
  $('#empty').hidden = true;
  grid.innerHTML = items.map(cardHtml).join('');
}

function renderCount(total) {
  $('#resultCount').textContent = `共 ${fmtNum(total)} 项`;
}

function renderPager(page, pages) {
  const pager = $('#pager');
  if (pages <= 1) { pager.innerHTML = ''; return; }
  const btns = [];
  btns.push(`<button type="button" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''}>上一页</button>`);
  const windowSize = 2;
  const nums = new Set([1, pages]);
  for (let i = page - windowSize; i <= page + windowSize; i++) {
    if (i >= 1 && i <= pages) nums.add(i);
  }
  const sorted = [...nums].sort((a, b) => a - b);
  let prev = 0;
  for (const n of sorted) {
    if (prev && n - prev > 1) btns.push('<span class="gap">…</span>');
    btns.push(`<button type="button" data-page="${n}" class="${n === page ? 'active' : ''}">${n}</button>`);
    prev = n;
  }
  btns.push(`<button type="button" data-page="${page + 1}" ${page >= pages ? 'disabled' : ''}>下一页</button>`);
  pager.innerHTML = btns.join('');
}

/* ---------------- 数据加载 ---------------- */
function syncUrl() {
  const qs = new URLSearchParams();
  DIMS.forEach((d) => { if (state[d]) qs.set(d, state[d]); });
  if (state.kind) qs.set('kind', state.kind);
  if (state.q) qs.set('q', state.q);
  if (state.sort) qs.set('sort', state.sort);
  if (state.page > 1) qs.set('page', String(state.page));
  const target = qs.toString() ? `?${qs}` : location.pathname;
  history.replaceState(null, '', target);
}

async function loadResources() {
  const qs = new URLSearchParams();
  DIMS.forEach((d) => { if (state[d]) qs.set(d, state[d]); });
  if (state.kind) qs.set('kind', state.kind);
  if (state.q) qs.set('q', state.q);
  if (state.sort) qs.set('sort', state.sort);
  qs.set('page', String(state.page));
  showSkeleton();
  try {
    const res = await fetch('/api/resources?' + qs.toString());
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '加载失败');
    facets = data.facets || {};
    totalPages = data.pages || 1;
    renderFilters();
    renderGrid(data.items || []);
    renderCount(data.total || 0);
    renderPager(data.page, data.pages);
    syncUrl();
  } catch (err) {
    $('#grid').innerHTML = '';
    $('#empty').hidden = false;
    $('#empty .empty-title').textContent = '加载失败';
    $('#empty .empty-sub').textContent = String(err.message || err);
  }
}

/* ---------------- 详情抽屉 ---------------- */
function closeDetail() {
  $('#drawer').hidden = true;
  $('#drawerMask').hidden = true;
  document.body.style.overflow = '';
}

function fileRow(itemId, file, index) {
  const ext = extOf(file.name);
  const previewable = ['HTML', 'HTM', 'PDF', 'TXT', 'MD'].includes(ext);
  const url = file.url || '/uploads/' + (file.path || '');
  return `<div class="dw-file">
    <span class="dw-file-ext" style="color:${EXT_COLOR[ext] || '#495057'}">${esc(ext)}</span>
    <div class="dw-file-main">
      <div class="dw-file-name">${esc(file.name)}</div>
      <div class="dw-file-meta">${fmtSize(file.size)}</div>
    </div>
    ${previewable ? `<a class="dw-file-view" href="${esc(url)}" target="_blank" rel="noopener">在线预览</a>` : ''}
    <a class="dw-download" href="/api/resources/${itemId}/download?i=${index}">下载</a>
  </div>`;
}

function openLightbox(list, index) {
  currentImages = list;
  lbIndex = index;
  updateLightbox();
  $('#lightbox').hidden = false;
}

function updateLightbox() {
  const img = currentImages[lbIndex];
  if (!img) return;
  $('#lbImg').src = img.url;
  $('#lbImg').alt = img.name || '';
  $('#lbCounter').textContent = `${lbIndex + 1} / ${currentImages.length}`;
  $('#lbPrev').hidden = currentImages.length <= 1;
  $('#lbNext').hidden = currentImages.length <= 1;
}

function closeLightbox() {
  $('#lightbox').hidden = true;
  $('#lbImg').src = '';
}

async function openDetail(id) {
  const drawer = $('#drawer');
  drawer.hidden = false;
  $('#drawerMask').hidden = false;
  document.body.style.overflow = 'hidden';
  const body = $('#drawerBody');
  body.innerHTML = `<div class="sk-line" style="height:22px;margin:0 0 16px"></div><div class="sk-line"></div><div class="sk-line"></div><div class="sk-line short"></div>`;
  try {
    const res = await fetch(`/api/resources/${id}`);
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '资料不存在');
    const item = data.item;
    const images = (item.files || []).filter((f) => f.type === 'image');
    const docs = (item.files || []).filter((f) => f.type !== 'image')
      .map((f) => ({ ...f, _index: item.files.indexOf(f) }));
    currentImages = images;

    const chips = [
      item.stage, item.grade, item.subject, item.version, item.volume, item.unit,
    ].filter(Boolean).map((t) => `<span class="dw-chip">${esc(t)}</span>`).join('');

    const gallery = images.length ? `
      <div>
        <p class="dw-section-title">
          <span>图集预览 · ${images.length} 张</span>
          <button type="button" class="btn-soft" style="height:28px;padding:0 12px;font-size:12px" data-zip="${item.id}">打包下载 ZIP</button>
        </p>
        <div class="dw-gallery">
          ${images.map((f, i) => `<div class="dw-thumb" data-index="${i}"><img src="${esc(f.url)}" loading="lazy" alt="${esc(f.name)}"><span>${i + 1}</span></div>`).join('')}
        </div>
      </div>` : '';

    const docsBlock = docs.length ? `
      <div>
        <p class="dw-section-title"><span>文档文件 · ${docs.length} 份</span></p>
        ${docs.map((f) => fileRow(item.id, f, f._index)).join('')}
      </div>` : '';

    body.innerHTML = `
      <div>
        <h2 class="dw-title">${esc(item.title)}</h2>
        <div class="dw-chips" style="margin-top:12px">${chips}</div>
      </div>
      ${item.summary ? `<p class="dw-summary">${esc(item.summary)}</p>` : ''}
      ${(item.tags || []).length ? `<div class="card-tags">${item.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join('')}</div>` : ''}
      <div class="dw-stats">
        <div class="dw-stat"><b>${fmtNum(item.views)}</b><span>浏览</span></div>
        <div class="dw-stat"><b>${item.file_count}</b><span>文件</span></div>
        <div class="dw-stat"><b>${fmtNum(item.downloads)}</b><span>下载</span></div>
      </div>
      ${gallery}
      ${docsBlock}
      <div class="dw-actions">
        ${images.length ? `<a class="btn-solid" href="/api/resources/${item.id}/zip">打包下载全部</a>` : ''}
        ${docs.length ? `<a class="btn-solid" href="/api/resources/${item.id}/download?i=${docs[0]._index}">下载文档</a>` : ''}
        ${!images.length && !docs.length ? '<span class="dw-chip">该资料暂无附件</span>' : ''}
      </div>`;
  } catch (err) {
    body.innerHTML = `<p class="dw-summary">${esc(err.message || '加载失败')}</p>`;
  }
}

/* ---------------- 事件 ---------------- */
function bindEvents() {
  $('#filterPanel').addEventListener('click', (e) => {
    const chip = e.target.closest('.chip');
    if (!chip) return;
    const dim = chip.dataset.dim;
    const value = chip.dataset.value || '';
    if (state[dim] === value) return;
    state[dim] = value;
    if (dim === 'stage') {
      const allowed = dimOptions('grade');
      if (state.grade && !allowed.includes(state.grade)) state.grade = '';
    }
    state.page = 1;
    loadResources();
  });

  $('#kindSeg').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-kind]');
    if (!btn) return;
    $('#kindSeg').querySelectorAll('button').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.kind = btn.dataset.kind || '';
    state.page = 1;
    loadResources();
  });

  $('#searchInput').addEventListener('input', (e) => {
    const val = e.target.value.trim();
    $('#searchClear').hidden = !val;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = val;
      state.page = 1;
      loadResources();
    }, 320);
  });

  $('#searchClear').addEventListener('click', () => {
    $('#searchInput').value = '';
    $('#searchClear').hidden = true;
    state.q = '';
    state.page = 1;
    loadResources();
  });

  $('#sortSelect').addEventListener('change', (e) => {
    state.sort = e.target.value;
    state.page = 1;
    loadResources();
  });

  $('#pager').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-page]');
    if (!btn || btn.disabled) return;
    const page = Number(btn.dataset.page);
    if (!page || page === state.page) return;
    state.page = page;
    loadResources();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });

  $('#grid').addEventListener('click', (e) => {
    const card = e.target.closest('.card');
    if (card) openDetail(card.dataset.id);
  });
  $('#grid').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('.card');
    if (card) { e.preventDefault(); openDetail(card.dataset.id); }
  });

  $('#resetBtn').addEventListener('click', () => {
    Object.assign(state, {
      stage: '', grade: '', subject: '', volume: '', version: '', unit: '',
      kind: '', q: '', sort: '', page: 1,
    });
    $('#searchInput').value = '';
    $('#searchClear').hidden = true;
    $('#sortSelect').value = '';
    $('#kindSeg').querySelectorAll('button').forEach((b) => {
      b.classList.toggle('active', (b.dataset.kind || '') === '');
    });
    loadResources();
  });

  $('#drawerClose').addEventListener('click', closeDetail);
  $('#drawerMask').addEventListener('click', closeDetail);

  $('#drawerBody').addEventListener('click', (e) => {
    const thumb = e.target.closest('.dw-thumb');
    if (thumb) {
      openLightbox(currentImages, Number(thumb.dataset.index));
      return;
    }
    const zipBtn = e.target.closest('[data-zip]');
    if (zipBtn) {
      toast('正在打包，请稍候…');
    }
  });

  $('#lbClose').addEventListener('click', closeLightbox);
  $('#lbPrev').addEventListener('click', () => {
    lbIndex = (lbIndex - 1 + currentImages.length) % currentImages.length;
    updateLightbox();
  });
  $('#lbNext').addEventListener('click', () => {
    lbIndex = (lbIndex + 1) % currentImages.length;
    updateLightbox();
  });
  $('#lightbox').addEventListener('click', (e) => {
    if (e.target === $('#lightbox')) closeLightbox();
  });

  document.addEventListener('keydown', (e) => {
    if (!$('#lightbox').hidden) {
      if (e.key === 'Escape') closeLightbox();
      if (e.key === 'ArrowLeft') { lbIndex = (lbIndex - 1 + currentImages.length) % currentImages.length; updateLightbox(); }
      if (e.key === 'ArrowRight') { lbIndex = (lbIndex + 1) % currentImages.length; updateLightbox(); }
      return;
    }
    if (e.key === 'Escape' && !$('#drawer').hidden) closeDetail();
  });
}

/* ---------------- 启动 ---------------- */
function applySite(site) {
  if (site.title) {
    $('#siteTitle').textContent = site.title;
    $('#footerTitle').textContent = site.title;
    document.title = site.title;
  }
  if (site.subtitle) $('#siteSubtitle').textContent = site.subtitle;
  if (site.notice) {
    $('#notice').innerHTML = `<span>${esc(site.notice)}</span>`;
    $('#notice').hidden = false;
  }
}

function readUrlState() {
  const qs = new URLSearchParams(location.search);
  DIMS.forEach((d) => {
    const v = qs.get(d);
    if (v) state[d] = v;
  });
  const kind = qs.get('kind');
  if (kind === 'image' || kind === 'doc') state.kind = kind;
  const q = qs.get('q');
  if (q) { state.q = q; $('#searchInput').value = q; $('#searchClear').hidden = false; }
  const sort = qs.get('sort');
  if (sort) { state.sort = sort; $('#sortSelect').value = sort; }
  const page = Number(qs.get('page'));
  if (page > 1) state.page = page;
  if (state.kind) {
    $('#kindSeg').querySelectorAll('button').forEach((b) => {
      b.classList.toggle('active', (b.dataset.kind || '') === state.kind);
    });
  }
}

async function boot() {
  bindEvents();
  readUrlState();
  try {
    const res = await fetch('/api/meta');
    meta = await res.json();
  } catch (err) {
    toast('站点信息加载失败，请刷新页面');
  }
  applySite(meta.site || {});
  await loadResources();
}

boot();
