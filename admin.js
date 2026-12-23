/* 知页 · 管理后台交互 */

const $ = (sel) => document.querySelector(sel);
const DIMS = ['stage', 'grade', 'subject', 'volume', 'version', 'unit'];
const DIM_LABELS = {
  stage: '学段', grade: '年级', subject: '学科',
  volume: '册次', version: '版本', unit: '单元',
};
const EXT_COLOR = {
  PDF: '#E63946', DOC: '#1C7ED6', DOCX: '#1C7ED6', XLS: '#0CA678', XLSX: '#0CA678',
  CSV: '#0CA678', PPT: '#E8590C', PPTX: '#E8590C', ZIP: '#7048E8', RAR: '#7048E8',
  '7Z': '#7048E8', TXT: '#868E96', MD: '#868E96', EPUB: '#B7791F',
};

let visible = false;
let optionsFlat = [];
let optionsByCat = {};
let resState = { q: '', kind: '', status: '', page: 1 };
let editingId = null;
let editFiles = [];
let editCover = '';
let optTab = 'stage';
let searchTimer = 0;
let siteInfo = {};

function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}
function fmtSize(n) {
  const v = Number(n) || 0;
  if (v < 1024) return v + ' B';
  if (v < 1048576) return (v / 1024).toFixed(v < 10240 ? 1 : 0) + ' KB';
  return (v / 1048576).toFixed(1) + ' MB';
}
function fmtNum(n) { return Number(n || 0).toLocaleString('zh-CN'); }
function extOf(name) {
  const m = /\.([a-zA-Z0-9]+)$/.exec(name || '');
  return m ? m[1].toUpperCase() : 'FILE';
}
function shortDate(v) { return String(v || '').slice(0, 10); }
function toast(msg, ms = 2200) {
  const el = $('#toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.hidden = true; }, ms);
}

async function api(path, opts = {}) {
  const options = { ...opts, credentials: 'same-origin' };
  if (options.body && !(options.body instanceof FormData)) {
    options.headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
    options.body = JSON.stringify(options.body);
  }
  const res = await fetch(path, options);
  let data = {};
  try { data = await res.json(); } catch (e) { data = { ok: false, error: '响应异常（' + res.status + '）' }; }
  if (res.status === 401 && !path.endsWith('/api/auth/login')) {
    showLogin();
    throw new Error('登录已过期，请重新登录');
  }
  if (!res.ok && data.error) throw new Error(data.error);
  if (data.need_confirm) throw new Error(data.error);
  return data;
}

/* ---------------- 登录 ---------------- */
function showLogin() {
  visible = false;
  $('#loginView').hidden = false;
  $('#appView').hidden = true;
  setTimeout(() => $('#pwdInput').focus(), 60);
}

async function enterApp() {
  visible = true;
  $('#loginView').hidden = true;
  $('#appView').hidden = false;
  await loadOptions();
  switchView('overview');
}

async function boot() {
  bindEvents();
  try {
    const me = await api('/api/auth/me');
    if (me.admin) {
      siteInfo = me.site || {};
      await enterApp();
      return;
    }
  } catch (e) { /* 未登录 */ }
  showLogin();
}

/* ---------------- 视图 ---------------- */
const VIEW_META = {
  overview: ['概览', '站点数据一览'],
  resources: ['资料管理', '上传、编辑、上下架与删除资料'],
  options: ['分类管理', '维护前台筛选维度中的选项'],
  settings: ['站点设置', '站点信息、管理密码与运行状态'],
};

function switchView(name) {
  document.querySelectorAll('.side-nav button').forEach((b) => {
    b.classList.toggle('active', b.dataset.view === name);
  });
  document.querySelectorAll('.view').forEach((v) => {
    v.hidden = v.id !== 'view-' + name;
  });
  const [title, sub] = VIEW_META[name] || ['', ''];
  $('#viewTitle').textContent = title;
  $('#viewSub').textContent = sub;
  if (name === 'overview') loadStats();
  if (name === 'resources') loadResources();
  if (name === 'options') { loadOptions().then(renderOptions); }
  if (name === 'settings') loadSettings();
}

/* ---------------- 概览 ---------------- */
async function loadStats() {
  try {
    const data = await api('/api/admin/stats');
    const s = data.stats;
    $('#dbPill').textContent = s.db + (s.db === 'SQLite' ? '' : '') + ' · 端口 ' + s.port;
    const cards = [
      { n: s.total, label: '资料总数', sub: `已上架 ${fmtNum(s.online)} 条` },
      { n: s.images, label: '图集', sub: `文档 ${fmtNum(s.docs)} 份` },
      { n: s.views, label: '累计浏览', sub: '含详情页浏览' },
      { n: s.downloads, label: '累计下载', sub: '含打包下载' },
    ];
    $('#kpiRow').innerHTML = cards.map((c) => `
      <div class="kpi"><b>${fmtNum(c.n)}</b><span>${c.label}</span><small>${c.sub}</small></div>`).join('');

    $('#recentList').innerHTML = (data.recent || []).map((r) => `
      <div class="recent-item" data-id="${r.id}">
        <div class="recent-thumb">${r.cover_url ? `<img src="${esc(r.cover_url)}" alt="">` : `<span class="doc-ext-mini" style="font-size:9.5px">${r.kind === 'image' ? 'IMG' : extOf('x.txt')}</span>`}</div>
        <div class="recent-main">
          <b>${esc(r.title)}</b>
          <span>${esc([r.stage, r.grade, r.subject].filter(Boolean).join(' · '))} · ${r.status ? '已上架' : '已下架'} · ${shortDate(r.updated_at)}</span>
        </div>
        <span class="recent-stat">浏览 ${fmtNum(r.views)}</span>
      </div>`).join('') || '<p class="panel-text">还没有资料，点击右上角「新增资料」开始上传。</p>';
  } catch (e) {
    toast(e.message);
  }
}

/* ---------------- 分类数据 ---------------- */
async function loadOptions() {
  const data = await api('/api/admin/options');
  optionsFlat = data.items || [];
  optionsByCat = {};
  DIMS.forEach((d) => { optionsByCat[d] = []; });
  optionsFlat.forEach((o) => {
    if (!optionsByCat[o.category]) optionsByCat[o.category] = [];
    optionsByCat[o.category].push(o);
  });
}

function getGradesFor(stage) {
  if (!stage) return optionsByCat.grade || [];
  const map = {
    '小学': ['一年级', '二年级', '三年级', '四年级', '五年级', '六年级'],
    '初中': ['七年级', '八年级', '九年级'],
    '高中': ['高一', '高二', '高三'],
  };
  const base = map[stage] || [];
  const all = (optionsByCat.grade || []).map((o) => o.name);
  if (!base.length) return optionsByCat.grade || [];
  const extra = all.filter((n) => !base.includes(n));
  return (optionsByCat.grade || []).filter((o) => base.includes(o.name))
    .concat(extra.filter((n) => !base.includes(n)).map((n) => ({ id: -1, name: n, count: 0 })));
}

function fillSelect(el, items, selected, emptyText = '未指定') {
  el.innerHTML = [`<option value="">${emptyText}</option>`]
    .concat(items.map((o) => {
      const name = typeof o === 'string' ? o : o.name;
      return `<option value="${esc(name)}">${esc(name)}</option>`;
    })).join('');
  setSelectValue(el, selected || '');
}

function setSelectValue(el, value) {
  if (!value) { el.value = ''; return; }
  const has = Array.from(el.options).some((o) => o.value === value);
  if (!has) {
    el.insertAdjacentHTML('beforeend', `<option value="${esc(value)}">${esc(value)}</option>`);
  }
  el.value = value;
}

/* ---------------- 资料列表 ---------------- */
function renderAdminTable(items) {
  const tbody = $('#adminTbody');
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:#ADB5BD;padding:44px 0">还没有符合条件的资料</td></tr>`;
    return;
  }
  tbody.innerHTML = items.map((it) => {
    const ext = extOf((it.first_file && it.first_file.name) || '');
    const thumb = it.cover_url
      ? `<img src="${esc(it.cover_url)}" alt="">`
      : `<span class="doc-ext-mini" style="color:${EXT_COLOR[ext] || '#868E96'}">${ext}</span>`;
    const cat = [it.stage, it.grade].filter(Boolean).join(' · ') || '未分类';
    const cat2 = [it.subject, it.version, it.volume].filter(Boolean).join(' · ');
    return `<tr>
      <td><div class="row-thumb">${thumb}</div></td>
      <td>
        <div class="row-title">${esc(it.title)}</div>
        <div class="row-sub">${(it.tags || []).map((t) => esc(t)).join(' / ') || (it.file_count + ' 个文件')}</div>
      </td>
      <td><div class="row-cat">${esc(cat)}<span>${esc(cat2 || '未设置版本')}</span></div></td>
      <td><span class="tag-kind">${it.kind === 'image' ? '图集' : '文档'}</span></td>
      <td><span class="tag-status ${it.status ? 'on' : 'off'}">${it.status ? '已上架' : '已下架'}</span></td>
      <td style="color:#868E96;font-size:12px">${fmtNum(it.views)} / ${fmtNum(it.downloads)}</td>
      <td style="color:#868E96;font-size:12px">${shortDate(it.updated_at)}</td>
      <td><div class="row-actions">
        <button type="button" data-act="edit" data-id="${it.id}">编辑</button>
        <button type="button" data-act="toggle" data-id="${it.id}" data-status="${it.status}">${it.status ? '下架' : '上架'}</button>
        <button type="button" data-act="del" data-id="${it.id}" class="danger">删除</button>
      </div></td>
    </tr>`;
  }).join('');
}

function renderAdminPager(page, pages) {
  const pager = $('#adminPager');
  if (pages <= 1) { pager.innerHTML = ''; return; }
  const btns = [`<button type="button" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''}>上一页</button>`];
  const nums = new Set([1, pages]);
  for (let i = page - 2; i <= page + 2; i++) if (i >= 1 && i <= pages) nums.add(i);
  let prev = 0;
  [...nums].sort((a, b) => a - b).forEach((n) => {
    if (prev && n - prev > 1) btns.push('<span style="color:#ADB5BD;align-self:center">…</span>');
    btns.push(`<button type="button" data-page="${n}" class="${n === page ? 'active' : ''}">${n}</button>`);
    prev = n;
  });
  btns.push(`<button type="button" data-page="${page + 1}" ${page >= pages ? 'disabled' : ''}>下一页</button>`);
  pager.innerHTML = btns.join('');
}

async function loadResources() {
  try {
    const qs = new URLSearchParams({ page: String(resState.page), page_size: '12' });
    if (resState.q) qs.set('q', resState.q);
    if (resState.kind) qs.set('kind', resState.kind);
    if (resState.status !== '') qs.set('status', resState.status);
    const data = await api('/api/admin/resources?' + qs.toString());
    renderAdminTable(data.items || []);
    renderAdminPager(data.page, data.pages);
    $('#adminCount').textContent = `共 ${fmtNum(data.total)} 条`;
  } catch (e) {
    toast(e.message);
  }
}

/* ---------------- 编辑弹窗 ---------------- */
function fillCategorySelects() {
  const stageSel = $('#fStage');
  const currentStage = stageSel.value;
  fillSelect(stageSel, optionsByCat.stage || []);
  if (currentStage) stageSel.value = currentStage;
  fillSelect($('#fGrade'), currentStage ? getGradesFor(currentStage) : (optionsByCat.grade || []));
  fillSelect($('#fSubject'), optionsByCat.subject || []);
  fillSelect($('#fVersion'), optionsByCat.version || []);
  fillSelect($('#fVolume'), optionsByCat.volume || []);
  fillSelect($('#fUnit'), optionsByCat.unit || []);
}

function renderUploadList() {
  const box = $('#uploadList');
  if (!editFiles.length) { box.innerHTML = ''; return; }
  box.innerHTML = editFiles.map((f, i) => `
    <div class="up-item">
      <div class="up-thumb">${f.type === 'image' ? `<img src="${esc(f.url || ('/uploads/' + f.path))}" alt="">` : `<span style="font-size:10px;font-weight:700;color:${EXT_COLOR[extOf(f.name)] || '#868E96'}">${extOf(f.name)}</span>`}</div>
      <div class="up-main">
        <div class="up-name">${esc(f.name)}</div>
        <div class="up-meta">${fmtSize(f.size)}${editCover === f.path ? ' · 当前封面' : ''}</div>
      </div>
      <div class="up-actions">
        ${f.type === 'image' ? `<button type="button" data-cover="${i}" class="${editCover === f.path ? 'active' : ''}">设为封面</button>` : ''}
        <button type="button" data-remove="${i}" class="del">移除</button>
      </div>
    </div>`).join('');
}

async function openEditor(id) {
  editingId = id || null;
  editFiles = [];
  editCover = '';
  $('#editorTitle').textContent = id ? '编辑资料' : '新增资料';
  $('#editorHint').textContent = '';
  $('#editorBody').scrollTop = 0;
  await loadOptions();
  fillCategorySelects();

  let item = null;
  if (id) {
    try {
      const data = await api('/api/resources/' + id);
      item = data.item;
    } catch (e) {
      toast(e.message);
      return;
    }
  }

  $('#fTitle').value = item ? item.title : '';
  setSelectValue($('#fStage'), item ? item.stage : '');
  fillSelect($('#fGrade'), item && item.stage ? getGradesFor(item.stage) : (optionsByCat.grade || []), item ? item.grade : '');
  setSelectValue($('#fSubject'), item ? item.subject : '');
  setSelectValue($('#fVersion'), item ? item.version : '');
  setSelectValue($('#fVolume'), item ? item.volume : '');
  setSelectValue($('#fUnit'), item ? item.unit : '');
  $('#fSummary').value = item ? item.summary : '';
  $('#fTags').value = item ? (item.tags || []).join(',') : '';
  $('#fStatus').value = item ? String(item.status) : '1';
  $('#fFeatured').value = item ? String(item.featured) : '0';
  const kind = item ? item.kind : 'image';
  document.querySelectorAll('#fKind input[name="kind"]').forEach((r) => {
    r.checked = r.value === kind;
  });
  if (item) {
    editFiles = (item.files || []).map((f) => ({ ...f, url: f.url || '/uploads/' + f.path }));
    editCover = item.cover || (editFiles.find((f) => f.type === 'image') || {}).path || '';
  }
  renderUploadList();
  $('#editorMask').hidden = false;
  $('#editor').hidden = false;
  document.body.style.overflow = 'hidden';
  setTimeout(() => $('#fTitle').focus(), 80);
}

function closeEditor() {
  $('#editorMask').hidden = true;
  $('#editor').hidden = true;
  document.body.style.overflow = '';
  editingId = null;
  editFiles = [];
  editCover = '';
}

async function uploadFileList(files) {
  const list = Array.from(files || []);
  if (!list.length) return;
  $('#editorHint').textContent = `正在上传 ${list.length} 个文件…`;
  const fd = new FormData();
  list.forEach((f) => fd.append('files', f));
  try {
    const res = await fetch('/api/admin/upload', { method: 'POST', body: fd, credentials: 'same-origin' });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '上传失败');
    data.files.forEach((f) => {
      editFiles.push(f);
      if (!editCover && f.type === 'image') editCover = f.path;
    });
    if (!$('#fKind input[value="image"]').checked && editFiles.every((f) => f.type !== 'image')) {
      // 保持用户选择
    }
    renderUploadList();
    $('#editorHint').textContent = `已上传 ${data.files.length} 个文件`;
  } catch (e) {
    $('#editorHint').textContent = '上传失败：' + e.message;
  }
}

async function saveResource() {
  const title = $('#fTitle').value.trim();
  if (!title) {
    $('#editorHint').textContent = '请填写资料标题';
    $('#fTitle').focus();
    return;
  }
  const kindInput = document.querySelector('#fKind input[name="kind"]:checked');
  const payload = {
    title,
    stage: $('#fStage').value,
    grade: $('#fGrade').value,
    subject: $('#fSubject').value,
    volume: $('#fVolume').value,
    version: $('#fVersion').value,
    unit: $('#fUnit').value,
    kind: kindInput ? kindInput.value : 'doc',
    summary: $('#fSummary').value.trim(),
    tags: $('#fTags').value.trim(),
    cover: editCover,
    files: editFiles.map((f) => ({
      name: f.name, path: f.path, size: f.size, mime: f.mime, type: f.type,
    })),
    status: $('#fStatus').value,
    featured: $('#fFeatured').value,
  };
  const btn = $('#editorSave');
  btn.disabled = true;
  try {
    if (editingId) {
      await api('/api/admin/resources/' + editingId, { method: 'PUT', body: payload });
    } else {
      await api('/api/admin/resources', { method: 'POST', body: payload });
    }
    toast('已保存');
    closeEditor();
    loadResources();
    loadStats();
  } catch (e) {
    $('#editorHint').textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

/* ---------------- 分类管理 ---------------- */
function renderOptions() {
  const tabs = DIMS.map((d) => `<button type="button" data-tab="${d}" class="${optTab === d ? 'active' : ''}">${DIM_LABELS[d]}<span style="color:#ADB5BD;margin-left:5px">${(optionsByCat[d] || []).length}</span></button>`).join('');
  $('#optTabs').innerHTML = tabs;
  const list = optionsByCat[optTab] || [];
  $('#optList').innerHTML = list.length ? list.map((o) => `
    <span class="opt-item">
      ${esc(o.name)}
      <span class="n">${o.count || 0}</span>
      <span class="op">
        <button type="button" data-edit="${o.id}" title="重命名">
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>
        </button>
        <button type="button" data-del="${o.id}" class="del" title="删除">
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16"/><path d="M9 7V5h6v2"/><path d="M6 7l1 13h10l1-13"/></svg>
        </button>
      </span>
    </span>`).join('') : '<p class="panel-text">该分类还没有选项，请在上方添加。</p>';
}

async function addOption() {
  const name = $('#optInput').value.trim();
  if (!name) return;
  try {
    await api('/api/admin/options', { method: 'POST', body: { category: optTab, name } });
    $('#optInput').value = '';
    await loadOptions();
    renderOptions();
    toast('已添加');
  } catch (e) { toast(e.message); }
}

async function renameOption(id) {
  const item = optionsFlat.find((o) => o.id === id);
  if (!item) return;
  const name = prompt('修改「' + item.name + '」的名称（已关联资料会同步更新）：', item.name);
  if (!name || name.trim() === item.name) return;
  try {
    await api('/api/admin/options/' + id, { method: 'PUT', body: { name: name.trim() } });
    await loadOptions();
    renderOptions();
    toast('已重命名');
  } catch (e) { toast(e.message); }
}

async function deleteOption(id) {
  const item = optionsFlat.find((o) => o.id === id);
  if (!item) return;
  if (!confirm(`确定删除「${item.name}」？\n若已有资料使用该选项，删除后这些资料的对应字段会被清空。`)) return;
  try {
    await api('/api/admin/options/' + id, { method: 'DELETE' });
    await loadOptions();
    renderOptions();
    toast('已删除');
  } catch (e) {
    // 被引用时后端返回 409
    try {
      await api('/api/admin/options/' + id + '?force=1', { method: 'DELETE' });
      await loadOptions();
      renderOptions();
      loadResources();
      toast('已删除，并清空了相关资料的该字段');
    } catch (err) {
      toast(err.message);
    }
  }
}

/* ---------------- 站点设置 ---------------- */
async function loadSettings() {
  try {
    const data = await api('/api/admin/settings');
    const s = data.settings;
    $('#setTitle').value = s.site_title || '';
    $('#setSubtitle').value = s.site_subtitle || '';
    $('#setNotice').value = s.site_notice || '';
    $('#setPageSize').value = s.page_size || 24;
    $('#infoList').innerHTML = [
      ['数据库', s.db],
      ['连接串', s.database_url],
      ['上传目录', s.uploads],
      ['服务端口', String(s.port)],
      ['程序版本', s.version],
    ].map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('');
    $('#demoText').textContent = s.demo_resources
      ? `当前有 ${s.demo_resources} 条首次启动生成的示例资料，删除后不可恢复。`
      : '示例资料已清理完毕。';
    $('#clearDemoBtn').disabled = !s.demo_resources;
  } catch (e) { toast(e.message); }
}

async function saveSite(e) {
  e.preventDefault();
  const btn = $('#siteSaveBtn');
  btn.disabled = true;
  try {
    const data = await api('/api/admin/settings', {
      method: 'POST',
      body: {
        site_title: $('#setTitle').value.trim(),
        site_subtitle: $('#setSubtitle').value.trim(),
        site_notice: $('#setNotice').value.trim(),
        page_size: Number($('#setPageSize').value) || 24,
      },
    });
    siteInfo = data.site || {};
    toast('站点信息已更新');
    loadStats();
  } catch (err) { toast(err.message); }
  finally { btn.disabled = false; }
}

async function savePassword(e) {
  e.preventDefault();
  try {
    await api('/api/admin/password', {
      method: 'POST',
      body: { old: $('#oldPwd').value, new: $('#newPwd').value },
    });
    $('#oldPwd').value = '';
    $('#newPwd').value = '';
    toast('密码已更新，下次登录请使用新密码');
  } catch (err) { toast(err.message); }
}

/* ---------------- 事件 ---------------- */
function bindEvents() {
  $('#loginForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const pwd = $('#pwdInput').value;
    if (!pwd) return;
    $('#loginBtn').disabled = true;
    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pwd }),
        credentials: 'same-origin',
      });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || '登录失败');
      $('#pwdInput').value = '';
      await enterApp();
    } catch (err) {
      toast(err.message, 3200);
      $('#pwdInput').select();
    } finally {
      $('#loginBtn').disabled = false;
    }
  });

  $('#logoutBtn').addEventListener('click', async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
    showLogin();
  });

  document.querySelectorAll('.side-nav button').forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.view));
  });

  document.querySelectorAll('[data-goto]').forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.goto));
  });

  $('#quickAdd').addEventListener('click', () => openEditor(null));
  if ($('#addBtn')) $('#addBtn').addEventListener('click', () => openEditor(null));

  $('#adminSearch').addEventListener('input', (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      resState.q = e.target.value.trim();
      resState.page = 1;
      loadResources();
    }, 300);
  });
  $('#filterKind').addEventListener('change', (e) => { resState.kind = e.target.value; resState.page = 1; loadResources(); });
  $('#filterStatus').addEventListener('change', (e) => { resState.status = e.target.value; resState.page = 1; loadResources(); });

  $('#adminPager').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-page]');
    if (!btn || btn.disabled) return;
    resState.page = Number(btn.dataset.page) || 1;
    loadResources();
  });

  $('#adminTbody').addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const id = Number(btn.dataset.id);
    const act = btn.dataset.act;
    if (act === 'edit') { openEditor(id); return; }
    if (act === 'toggle') {
      const next = btn.dataset.status === '1' ? 0 : 1;
      try {
        await api('/api/admin/resources/' + id + '/status', { method: 'POST', body: { status: next } });
        toast(next ? '已上架' : '已下架');
        loadResources();
        loadStats();
      } catch (err) { toast(err.message); }
      return;
    }
    if (act === 'del') {
      if (!confirm('确定删除这条资料？\n该资料的上传文件副本会一并从 data/uploads 移除，删除后不可恢复。')) return;
      try {
        await api('/api/admin/resources/' + id, { method: 'DELETE' });
        toast('已删除');
        loadResources();
        loadStats();
      } catch (err) { toast(err.message); }
    }
  });

  $('#recentList').addEventListener('click', (e) => {
    const row = e.target.closest('.recent-item');
    if (row) openEditor(Number(row.dataset.id));
  });

  // 弹窗
  $('#editorClose').addEventListener('click', closeEditor);
  $('#editorCancel').addEventListener('click', closeEditor);
  $('#editorMask').addEventListener('click', closeEditor);
  $('#editorSave').addEventListener('click', saveResource);

  $('#fStage').addEventListener('change', (e) => {
    const stage = e.target.value;
    fillSelect($('#fGrade'), stage ? getGradesFor(stage) : (optionsByCat.grade || []));
  });

  $('#dropZone').addEventListener('click', () => $('#fileInput').click());
  $('#fileInput').addEventListener('change', (e) => {
    uploadFileList(e.target.files);
    e.target.value = '';
  });
  ['dragenter', 'dragover'].forEach((ev) => {
    $('#dropZone').addEventListener(ev, (e) => {
      e.preventDefault();
      $('#dropZone').classList.add('drag');
    });
  });
  ['dragleave', 'drop'].forEach((ev) => {
    $('#dropZone').addEventListener(ev, (e) => {
      e.preventDefault();
      $('#dropZone').classList.remove('drag');
    });
  });
  $('#dropZone').addEventListener('drop', (e) => {
    if (e.dataTransfer && e.dataTransfer.files) uploadFileList(e.dataTransfer.files);
  });

  $('#uploadList').addEventListener('click', (e) => {
    const coverBtn = e.target.closest('button[data-cover]');
    if (coverBtn) {
      const f = editFiles[Number(coverBtn.dataset.cover)];
      if (f) { editCover = f.path; renderUploadList(); }
      return;
    }
    const rmBtn = e.target.closest('button[data-remove]');
    if (rmBtn) {
      const idx = Number(rmBtn.dataset.remove);
      const f = editFiles[idx];
      if (f && editCover === f.path) editCover = '';
      editFiles.splice(idx, 1);
      renderUploadList();
    }
  });

  // 分类管理
  $('#optTabs').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-tab]');
    if (!btn) return;
    optTab = btn.dataset.tab;
    renderOptions();
  });
  $('#optAddBtn').addEventListener('click', addOption);
  $('#optInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') addOption(); });
  $('#optList').addEventListener('click', (e) => {
    const editBtn = e.target.closest('button[data-edit]');
    if (editBtn) { renameOption(Number(editBtn.dataset.edit)); return; }
    const delBtn = e.target.closest('button[data-del]');
    if (delBtn) deleteOption(Number(delBtn.dataset.del));
  });

  // 设置
  $('#siteForm').addEventListener('submit', saveSite);
  $('#pwdForm').addEventListener('submit', savePassword);
  $('#clearDemoBtn').addEventListener('click', async () => {
    if (!confirm('确定删除全部示例资料？\n仅删除首次启动生成的示例内容，你自己上传的资料不受影响，删除后不可恢复。')) return;
    try {
      const data = await api('/api/admin/demo/clear', { method: 'POST' });
      toast(`已删除 ${data.removed} 条示例资料`);
      loadSettings();
      loadStats();
    } catch (err) { toast(err.message); }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('#editor').hidden) closeEditor();
  });
}

boot();
