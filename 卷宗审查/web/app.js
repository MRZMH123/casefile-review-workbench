import {renderBoard, renderExtraction, renderReport} from './results.js?v=case-originals-2';
import {drawSeals,showSeal} from './seals.js';
const openSeal = target => showSeal(target,request);
const sealCache = new Map();

const byId = id => document.getElementById(id);
const steps = [...document.querySelectorAll('[data-step]')];
const panels = [...document.querySelectorAll('[data-panel]')];
// source 是带原文分组的输入，plan 是拆解计划，snapshot 是服务端已保存的审查结果。
let source = null, issues = [], plan = null, snapshot = null, busy = false, step = 0;
// 原文件链接只在当前浏览器标签页内有效，切换卷宗后释放。
let originals = new Map();
let editableDraft = false;
let confirmed = false;

function node(tag, text, cls) {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  if (cls) item.className = cls;
  return item;
}

function message(text = '', kind = '') {
  const status = byId('status');
  status.textContent = text;
  status.dataset.kind = kind;
}

function syncControls() {
  const hasMaterial = Boolean(source || snapshot);
  for (const id of ['caseId', 'caseType']) byId(id).readOnly = busy || !source || Boolean(snapshot);
  for (const id of ['caseFile', 'loadSample', 'sampleType', 'openCase', 'openCaseId']) byId(id).disabled = busy;
  for (const picker of byId('pdfOriginals').querySelectorAll('input')) picker.disabled = busy;
  byId('classify').disabled = busy || !source || Boolean(snapshot);
  byId('goPlan').disabled = busy || !hasMaterial || !byId('caseType').value.trim();
  byId('generatePlan').disabled = busy || !confirmed || !source || Boolean(snapshot);
  byId('runReview').disabled = busy || !confirmed || !source || !plan || Boolean(snapshot);
  byId('goReport').disabled = byId('downloadReport').disabled = busy || !snapshot;
  for (const id of ['exportWord','exportPdf','printReport']) byId(id).disabled = busy || !snapshot;
  steps.forEach((button, index) => {
    button.disabled = busy || (index === 1 && !confirmed) || (index > 1 && !snapshot);
    if (index === step) button.setAttribute('aria-current', 'step');
    else button.removeAttribute('aria-current');
  });
  byId('workspace').setAttribute('aria-busy', String(busy));
  byId('downloadSource').hidden = !source;
  byId('downloadSource').disabled = busy || !source;
  byId('caseMeta').textContent = [byId('caseId').value.trim(), snapshot && '版本 ' + snapshot.revision]
    .filter(Boolean).join(' · ') || '尚未导入';
}

function go(index) {
  step = index;
  panels.forEach((panel, n) => { panel.hidden = n !== index; });
  syncControls();
  byId('workspace').focus({preventScroll: true});
  window.scrollTo({top: 0});
}

// 所有请求均发给当前工作台；访问令牌来自本页输入，模型密钥始终留在 FastAPI。
async function request(path, body, mode = false) {
  const headers = {};
  const token = byId('authToken').value.trim();
  if (token) headers.Authorization = 'Bearer ' + token;
  const binary = body instanceof Blob;
  if (body !== undefined) headers['Content-Type'] = binary ? 'application/octet-stream' : 'application/json';
  let response;
  try {
    response = await fetch(path, {method: body === undefined ? 'GET' : 'POST',
      headers, body: body === undefined || binary ? body : JSON.stringify(body), cache: 'no-store'});
  } catch {
    throw Error('无法连接卷宗审查服务，请检查本机服务或网络连接。');
  }
  if (!response.ok) {
    if (response.status === 404 && path.startsWith('/import/document?'))
      throw Error('当前服务缺少卷宗导入接口。请启动新版工作台，并打开启动窗口显示的网址。');
    const errors = {401: '请在右上角“访问设置”填写工作台令牌。', 403: '当前连接缺少工作台访问权限。',
      404: '未找到该编号的案件。', 409: '案件版本已更新，请在“导入卷宗”中按编号打开最新结果。',
      413: '文件过大，请拆成较小的材料后分别导入。', 415: '暂不支持这种文件格式。',
      422: '提交的数据不符合卷宗格式，请核对材料、原文位置和操作内容。',
      502: '模型调用或结果校验失败，可重试本步骤。', 503: '服务端模型尚未配置。'};
    const detail = (await response.json().catch(() => ({}))).detail;
    const specific = typeof detail === 'string' ? detail : detail?.message;
    throw Error([401, 403, 409].includes(response.status) ? errors[response.status]
      : specific || errors[response.status] || '服务暂时无法完成本次操作。');
  }
  if (mode === 'blob') return response.blob();
  return mode ? response.text() : response.json();
}

async function perform(progress, work) {
  if (busy) throw Error('上一步正在处理。');
  busy = true;
  syncControls();
  message(progress, 'working');
  try { await work(); }
  catch (error) {
    message(error.message, 'error');
    throw error; // 人工操作表单保留填写内容，并可在弹窗内显示同一条错误。
  } finally { busy = false; syncControls(); }
}

function onClick(id, action) {
  byId(id).addEventListener('click', () => {
    Promise.resolve().then(action).catch(error => message(error.message, 'error'));
  });
}

function randomId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(6)),
    n => n.toString(16).padStart(2, '0')).join('');
}

function sample(kind) {
  const driving = kind === 'driving';
  const units = driving ? [
    {document: '模拟询问笔录', context: [], body: [
      {ref: '第1页第1行', kind: '问', text: '问：演示当日如何出行？'},
      {ref: '第1页第2行', kind: '答', text: '答：示例甲方称其驾驶了车辆。'}
    ]}
  ] : [
    {document: '模拟借条', context: [], body: [
      {ref: '第1页第1行', kind: '书证', text: '示例乙方向示例甲方借款100元。'}
    ]},
    {document: '模拟收条', context: [], body: [
      {ref: '第1页第1行', kind: '书证', text: '示例乙方称已收到100元。'}
    ]}
  ];
  return {case: {id: '虚构演示-' + randomId(), type: '', units}, issues: []};
}

const text = v => typeof v === 'string' && v.trim().length > 0;
const dictionary = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const has = (object, key) => object != null && Object.hasOwn(object, key);

function parsePdfSources(input, units) {
  if (!dictionary(input)) throw Error('PDF 原件索引格式无效。');
  const documents = new Set(units.map(unit => unit.document));
  for (const [documentName, pdf] of Object.entries(input)) {
    if (!documents.has(documentName) ||
        !/^[a-f0-9]{64}$/.test(pdf?.sha256) || !dictionary(pdf.lines) ||
        !dictionary(pdf.refs) || !dictionary(pdf.drafts))
      throw Error('材料的 PDF 指纹或原页索引无效：' + documentName);
    for (const [id, line] of Object.entries(pdf.lines)) {
      if (line?.id !== id || !Number.isInteger(line.page) || line.page < 1 ||
          !['native', 'ocr'].includes(line.method) || typeof line.original_text !== 'string' ||
          typeof line.needs_review !== 'boolean' || !(line.confidence === null ||
            (Number.isFinite(line.confidence) && line.confidence >= 0 && line.confidence <= 1)) ||
          !Array.isArray(line.polygon) || line.polygon.length < 3 || !line.polygon.every(point =>
            Array.isArray(point) && point.length === 2 && point.every(n => Number.isFinite(n) && n >= 0 && n <= 1)))
        throw Error('PDF 的原页行记录损坏：' + documentName + ' · ' + id);
    }
    for (const [ref, ids] of Object.entries(pdf.refs))
      if (!Array.isArray(ids) || !ids.every(id => typeof id === 'string' && has(pdf.lines, id)) ||
          !has(pdf.drafts, ref) || typeof pdf.drafts[ref] !== 'string')
        throw Error('PDF 行索引无法对应识别稿：' + documentName + ' · ' + ref);
  }
  return input;
}

function parseUnits(units) {
  if (!Array.isArray(units) || !units.length) throw Error('卷宗缺少材料单元。');
  return units.map((unit, i) => {
    if (!text(unit?.document) || !Array.isArray(unit.body) || !Array.isArray(unit.context ?? []))
      throw Error('第 ' + (i + 1) + ' 个材料单元缺少材料名或页段列表。');
    for (const span of [...(unit.context ?? []), ...unit.body])
      if (!text(span?.ref) || !text(span.kind) || typeof span.text !== 'string')
        throw Error('每个页段须有定位 ref、类别 kind 和原文 text。');
    return {document: unit.document, context: unit.context ?? [], body: unit.body};
  });
}

function parseDossier(raw) {
  const data = raw?.case ?? raw;
  if (!text(data?.id) || typeof (data.type ?? '') !== 'string') throw Error('卷宗需包含案件编号 id 和材料列表 units。');
  const units = parseUnits(data.units);
  const list = raw.issues ?? [];
  if (!Array.isArray(list) || list.some(i => !text(i?.id) || !text(i.label)))
    throw Error('待证事实列表 issues 中的每一项都需要编号 id 和名称 label。');
  const warnings = data.import_warnings ?? [], edits = data.import_edits ?? [];
  if (!Array.isArray(warnings) || !warnings.every(text) || !Array.isArray(edits) ||
      !edits.every(e => text(e?.document) && text(e?.ref) &&
        ['before_kind', 'before_text', 'after_kind', 'after_text'].every(k => typeof e[k] === 'string')))
    throw Error('文件中的导入提示或校对记录格式无效。');
  const pdfSources = parsePdfSources(data.pdf_sources ?? {}, units);
  return {case: {id: data.id, type: data.type ?? '', units, import_warnings: warnings, import_edits: edits,
    pdf_sources: pdfSources,seal_sources:data.seal_sources ?? {}}, issues: list};
}

function download(text, filename, type) {
  const url = URL.createObjectURL(new Blob([text], {type}));
  const link = node('a');
  link.href = url;
  link.download = filename.replace(/[<>:"/\\|?*\x00-\x1F]/g, '_');
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function readInputs(requireType = true) {
  if (snapshot) return;
  if (!source) throw Error('请先载入卷宗。');
  const id = byId('caseId').value.trim(), type = byId('caseType').value.trim();
  if (!id || (requireType && !type)) throw Error('请核对案件编号和案由。');
  source = {...source, id, type};
}

function setOriginals(files = new Map()) {
  for (const entry of originals.values()) if (entry.url) URL.revokeObjectURL(entry.url);
  originals = files;
}

function originalLink(documentName, ref = '') {
  const entry = originals.get(documentName);
  if (!entry) return null;
  const pdf = entry.format === 'pdf';
  if (!entry.url) {
    const type = pdf ? 'application/pdf' : 'application/octet-stream';
    entry.url = URL.createObjectURL(new Blob([entry.file], {type}));
  }
  const label = pdf ? '打开 PDF 原件' : entry.format === 'json' ? '下载 JSON 原件' : '下载所选 Word 原件';
  const link = node('a', label, 'original-link');
  const page = pdf && /第\s*(\d+)\s*页/.exec(ref);
  link.href = entry.url + (page ? '#page=' + page[1] : '');
  if (pdf) { link.target = '_blank'; link.rel = 'noopener noreferrer'; }
  else link.download = entry.file.name;
  return link;
}

async function pdfFingerprint(file) {
  if (!file.size || file.size > 64 * 1024 * 1024) throw Error('请选择不超过 64 MiB 的原始 PDF。');
  if (crypto.subtle) {
    const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
    return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
  }
  // 在未启用 Web Crypto 的局域网 HTTP 页面，由同一工作台计算文件字节的摘要。
  return (await request('/import/fingerprint?filename=' + encodeURIComponent(file.name), file)).sha256;
}

function drawPdfOriginals() {
  const panel = byId('pdfOriginals');
  panel.replaceChildren();
  // 新版由实际识别出的 PDF 索引决定哪些材料可核验。未保存索引的旧案仍可浏览已存页段。
  const names = source?.pdf_sources ? Object.keys(source.pdf_sources) :
    new Set(source?.units.map(unit => unit.document).filter(name => /\.pdf$/i.test(name)));
  for (const name of names) {
    const existing = originals.get(name);
    if (existing && !existing.reconnected) continue;
    const pdf = has(source.pdf_sources, name) && source.pdf_sources[name];
    const row = node('div', null, 'pdf-binding');
    row.append(node('strong', name));
    if (existing) {
      row.append(node('p', '已核对文件指纹，原件已连接。', 'quiet'));
    } else if (!pdf) {
      row.append(node('p', '这份旧材料未保存文件指纹，可查阅已存页段。', 'quiet'));
    } else {
      row.append(node('p', '选择原 PDF 核对文件内容，恢复本次查看的原件链接。', 'quiet'));
      const label = node('label', null, 'file-button secondary');
      const picker = node('input');
      picker.type = 'file';
      picker.setAttribute('aria-label', '核对 PDF 原件 ' + name);
      picker.onchange = () => {
        const file = picker.files[0]; picker.value = '';
        if (!file) return;
        perform('正在核对 ' + name + ' 的文件指纹…', async () => {
          if (await pdfFingerprint(file) !== pdf.sha256)
            throw Error('文件指纹不一致。请重新选择与「' + name + '」导入时内容相同的 PDF。');
          originals.set(name, {file, format: 'pdf', url: null, reconnected: true});
          drawMaterials(true);
          message('指纹核对通过，已恢复「' + name + '」的原件链接。', 'success');
        }).catch(() => {});
      };
      label.append(picker, node('span', '核对 PDF 原件'));
      row.append(label);
    }
    panel.append(row);
  }
}

function pdfSpan(documentName, ref) {
  if (!has(source?.pdf_sources, documentName)) return null;
  const pdf = source.pdf_sources[documentName];
  if (!has(pdf.refs, ref) || !pdf.refs[ref].length) return null;
  return {draft: pdf.drafts[ref], lines: pdf.refs[ref].map(id => pdf.lines[id])};
}

function addLinePreview(container, provenance, open = false) {
  const details = node('details', null, 'line-preview');
  details.open = open;
  details.append(node('summary', '原页文字（' + provenance.lines.length + ' 行）'));
  for (const line of provenance.lines) {
    const label = [line.id, line.method === 'ocr' ? 'OCR 识别稿' : 'PDF 文字层'];
    if (line.method === 'ocr' && Number.isFinite(line.confidence))
      label.push('识别分 ' + line.confidence.toFixed(2));
    if (line.needs_review) label.push('需对照原件');
    details.append(node('p', label.join(' · '), line.needs_review ? 'line-flag' : 'meta'),
      node('blockquote', line.original_text));
  }
  container.append(details);
}

function drawImportNotes() {
  const box = byId('importNotes');
  box.replaceChildren();
  const warnings = source?.import_warnings ?? [];
  if (warnings.length) {
    const note = node('details', null, 'notice import-note');
    note.append(node('summary', '导入提示（' + warnings.length + '）'));
    const list = node('ul');
    for (const warning of warnings) list.append(node('li', warning));
    note.open = warnings.length <= 5;
    note.append(list);
    box.append(note);
  }
  const edits = source?.import_edits ?? [];
  if (edits.length) {
    const note = node('details', null, 'entry import-note');
    note.append(node('summary', '页段校对记录（' + edits.length + '）'));
    note.addEventListener('toggle', () => {
      if (!note.open || note.children.length > 1) return;
      for (const edit of edits) {
        const item = node('div');
        item.append(node('p', edit.document + ' · ' + edit.ref, 'caption'),
          node('p', '校对前（' + edit.before_kind + '）'), node('blockquote', edit.before_text || '无文字'),
          node('p', '校对后（' + edit.after_kind + '）'), node('blockquote', edit.after_text || '无文字'));
        note.append(item);
      }
    });
    box.append(note);
  }
}

function editSpan(documentName, span) {
  const pdf = pdfSpan(documentName, span.ref);
  const savedPdf = Boolean(snapshot && has(source?.pdf_sources, documentName));
  if ((!editableDraft && !savedPdf) || busy) return;
  const dialog = node('dialog', null, 'review-dialog');
  dialog.setAttribute('aria-label', '校对页段');
  const form = node('form', null, 'rows');
  form.append(node('h3', '校对页段'), node('p', documentName + ' · ' + span.ref, 'meta'));
  const original = originalLink(documentName, span.ref);
  if (original) form.append(original);
  if (pdf) addLinePreview(form, pdf, true);
  form.append(node('p', savedPdf ? '保存后将重新拆解任务并调用模型审查，成功后更新本案版本。'
    : '请按原件核对文字和类别。校对前后的内容会随案件保存。', 'quiet'));
  const kindLabel = node('label', '页段类别', 'field'), kind = node('select');
  for (const value of new Set([span.kind, '记录', '陈述', '问', '答', '待核']))
    kind.add(new Option(value, value));
  kindLabel.append(kind);
  const bodyLabel = node('label', pdf ? '校对稿' : '页段文字', 'field'), body = node('textarea');
  body.rows = 5;
  // 首次校对待核页段时预填该片段的精确识别稿，跨段的同一物理行不会被重复抄入。
  const wasEdited = (source.import_edits ?? []).some(e => e.document === documentName && e.ref === span.ref);
  body.value = span.text || (!wasEdited && pdf ? pdf.draft : '');
  bodyLabel.append(body);
  const error = node('p', '', 'notice');
  error.setAttribute('role', 'alert');
  error.hidden = true;
  const controls = node('div', null, 'controls');
  const cancel = node('button', '取消', 'secondary');
  const save = node('button', savedPdf ? '保存并重新审查' : '保存校对', 'primary');
  cancel.type = 'button';
  cancel.onclick = () => dialog.close();
  save.type = 'submit';
  controls.append(cancel, save);
  form.append(kindLabel, bodyLabel, error, controls);
  form.onsubmit = async event => {
    event.preventDefault();
    if (busy) return;
    const editedText = body.value.trim() ? body.value : '';
    const editedKind = editedText ? kind.value : '待核';
    if (editedText && editedKind === '待核') {
      error.textContent = '补录文字后，请按原件选择记录、陈述、问或答。';
      error.hidden = false;
      return;
    }
    const changed = span.text !== editedText || span.kind !== editedKind;
    if (!changed && !(pdf && !wasEdited && editedText)) { dialog.close(); return; }
    const audit = {document: documentName, ref: span.ref, before_kind: span.kind, before_text: span.text,
      after_kind: editedKind, after_text: editedText};
    // 同一页段亦可能作为问答上下文出现。先组装独立版本，失败时当前草稿和旧清单都能继续使用。
    const correctedSpan = part => part.ref === span.ref ? {...part, kind: editedKind, text: editedText} : part;
    const revised = {...source, import_edits: [...(source.import_edits ?? []), audit],
      units: source.units.map(unit => unit.document !== documentName ? unit : {...unit,
        context: unit.context.map(correctedSpan), body: unit.body.map(correctedSpan)})};
    if (!savedPdf) {
      source = revised;
      plan = null;
      confirmed = false;
      byId('caseBasis').textContent = '页段已校对，请重新识别或核定案由。';
      drawMaterials(true); drawPlan(); syncControls();
      message('已保存页段校对。后续审查使用校对后的文字和类别。', 'success');
      dialog.close();
      return;
    }
    error.hidden = true;
    save.disabled = cancel.disabled = body.disabled = kind.disabled = true;
    try {
      await perform('正在按校对稿重新拆解并审查…', async () => {
        const saved = await request('/review', {case: revised, issues, expected_revision: snapshot.revision});
        source = revised;
        displaySnapshot(saved);
        drawMaterials(true);
        message('校对稿、证据与清单已保存为本案版本 ' + saved.revision + '。', 'success');
      });
      dialog.close();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally { save.disabled = cancel.disabled = body.disabled = kind.disabled = false; }
  };
  dialog.append(form);
  dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  dialog.addEventListener('close', () => dialog.remove(), {once: true});
  document.body.append(dialog);
  dialog.showModal();
}

function drawMaterials(keepView = false) {
  const keys=source?.seal_sources||{};
  const current=source;
  byId('sealImport').replaceChildren();
  Promise.all(Object.entries(keys).map(async ([name,key])=>{
    if(!sealCache.has(key))sealCache.set(key,await request('/seals/'+encodeURIComponent(key)));
    return [name,sealCache.get(key)];
  })).then(entries=>{if(source===current)drawSeals(byId('sealImport'),Object.fromEntries(entries),openSeal)})
    .catch(err=>{if(source===current)byId('sealImport').textContent=err.message});
  const list = byId('materialList');
  const existingRows = keepView ? [...list.querySelectorAll(':scope > details.entry')] : [];
  const opened = new Set(existingRows.flatMap((row, index) => row.open ? [index] : []));
  list.replaceChildren();
  drawImportNotes();
  drawPdfOriginals();
  const legacyDoc = Array.from(originals.values()).some(entry => entry.format === 'doc') ||
    source?.import_warnings?.some(note => note.includes(' · DOC 按提取后的正文段序定位'));
  byId('legacyNote').hidden = !legacyDoc;
  if (!source) { list.append(node('p', '原文可在“审查证据”中查看。', 'quiet')); return; }
  // 初次只绘制一批材料，长卷宗按需展开，完整输入仍传给后端的分块流程。
  const units = source.units;
  let shown = 0;
  const more = node('button', '显示更多材料', 'secondary');
  more.type = 'button';
  function appendBatch(batchSize = 12) {
    more.remove();
    const end = Math.min(shown + batchSize, units.length);
    for (; shown < end; shown++) {
      const unit = units[shown];
      const row = node('details', null, 'entry'), entry = node('summary', unit.document);
      const spans = [...unit.context, ...unit.body];
      const locator = spans.map(s => s.ref);
      const range = locator.length > 1 ? locator[0] + ' 至 ' + locator.at(-1) : locator[0];
      entry.append(node('span', range ? ' · ' + range : ' · 无正文', 'meta'));
      row.append(entry);
      row.open = keepView ? opened.has(shown) : units.length <= 3;
      const original = originalLink(unit.document, locator[0]);
      if (original) row.append(original);
      for (const span of spans) {
        const part = node('div', null, 'draft-span');
        part.dataset.document = unit.document;
        part.dataset.ref = span.ref;
        const pdf = pdfSpan(unit.document, span.ref);
        const label = source.import_edits?.some(e => e.document === unit.document && e.ref === span.ref)
          ? ' · 人工校对稿' : '';
        part.append(node('p', span.ref + ' · ' + span.kind + label, 'meta'), node('blockquote', span.text || '原文待核'));
        if (pdf) addLinePreview(part, pdf, !span.text);
        if (editableDraft || (snapshot && has(source.pdf_sources, unit.document))) {
          const edit = node('button', '校对页段', 'secondary');
          edit.type = 'button';
          edit.onclick = () => editSpan(unit.document, span);
          part.append(edit);
        }
        row.append(part);
      }
      list.append(row);
    }
    if (shown < units.length) list.append(more);
  }
  more.onclick = () => appendBatch();
  appendBatch(Math.max(12, existingRows.length));
}

function drawPlan() {
  const list = byId('planContent');
  list.replaceChildren();
  if (!plan) { list.append(node('p', '点击“生成任务计划”后，可在此核对各份材料的处理任务。', 'quiet')); return; }
  const names = {extract_document: '摘录材料', flag_unreadable: '标记待核页段', compose_overview: '汇总案件概览'};
  // 合格的计划可能把汇总任务写在数组首位。按依赖顺序展示，与后端执行顺序一致。
  const ordered = plan.tasks.filter(task => !task.depends_on.length);
  const waiting = new Map(plan.tasks.map(task => [task.id, task.depends_on.length]));
  const children = new Map(plan.tasks.map(task => [task.id, []]));
  for (const task of plan.tasks)
    for (const parent of task.depends_on) children.get(parent).push(task);
  for (const ready of ordered) {
    for (const next of children.get(ready.id)) {
      const remaining = waiting.get(next.id) - 1;
      waiting.set(next.id, remaining);
      if (!remaining) ordered.push(next);
    }
  }
  const number = new Map(ordered.map((task, i) => [task.id, i + 1]));
  for (const [i, task] of ordered.entries()) {
    const row = node('article', null, 'entry');
    row.append(node('h4', '任务 ' + (i + 1) + ' · ' + names[task.op]), node('p', task.document || '全案材料'));
    if (task.refs.length) row.append(node('p', '待核位置 · ' + task.refs.join('、'), 'meta'));
    if (task.depends_on.length) row.append(node('p', '先完成任务 ' + task.depends_on.map(id => number.get(id)).join('、'), 'meta'));
    list.append(row);
  }
}

function loadDraft(imported, editable = false, files = new Map()) {
  setOriginals(files);
  editableDraft = editable;
  source = imported.case;
  issues = imported.issues;
  plan = snapshot = null;
  confirmed = false;
  for (const id of ['extractionContent', 'boardContent', 'reportContent']) byId(id).replaceChildren();
  byId('caseId').value = source.id;
  byId('caseType').value = source.type;
  byId('caseBasis').textContent = '等待识别案由。';
  byId('caseFile').value = '';
  drawMaterials();
  drawPlan();
  go(0);
}

function displaySnapshot(saved) {
  const wasDraft = !snapshot;
  snapshot = saved;
  drawSeals(byId('sealBoard'),saved.seal_results||{},openSeal);
  editableDraft = false;
  plan = saved.plan;
  issues = Object.values(saved.board.issues);
  byId('caseId').value = byId('openCaseId').value = saved.case_id;
  byId('caseType').value = saved.extraction.case_type;
  confirmed = true;
  byId('caseBasis').textContent = '本次审查采用的案由。';
  renderExtraction(byId('extractionContent'), saved, source ? submitCorrection : null);
  renderBoard(byId('boardContent'), saved, submitMove, {
    supplement: data => perform('正在保存补证意见…',async () => {
      displaySnapshot(await request('/board/supplement',{case_id:saved.case_id,expected_revision:saved.revision,...data}));
      message('补证意见已保存。','success');
    }),
    decide: data => perform('正在保存人工复核意见…',async () => {
      await request('/report',{case_id:saved.case_id,expected_revision:saved.revision,decisions:[data]});
      displaySnapshot(await request('/cases/'+encodeURIComponent(saved.case_id)));
      message('人工复核意见已保存。','success');
    }),
    originals: () => request('/board/case-originals?' + new URLSearchParams({case_id: saved.case_id})),
    classify: source => perform('正在用要件映射技能逐项核对全案原卷…', async () => {
      const next = await request('/board/preclassify-case', {case_id: saved.case_id, expected_revision: saved.revision,
        source_case_id: source.case_id, source_revision: source.revision, document: source.document});
      displaySnapshot(next);
      const warnings = Object.keys(next.match_warnings || {}).length;
      message(warnings ? '已保存核对结果，仍有 ' + warnings + ' 个事项需查看提示。' : '全案原卷核对结果已保存。',
        warnings ? 'notice' : 'success');
    })
  });
  renderReport(byId('reportContent'), saved.report, saved.report_layout,openSeal);
  if (wasDraft) drawMaterials();
  drawPlan();
  syncControls();
}

function submitMove(move) {
  return perform('正在保存人工归类…', async () => {
    displaySnapshot(await request('/board/move', move));
    message('已保存归类，审查清单已更新。', 'success');
  });
}

function submitCorrection(edit) {
  return perform('正在依据原句补录并更新审查结果…', async () => {
    displaySnapshot(await request('/review', {case: source, plan, issues,
      expected_revision: snapshot.revision, corrections: [edit]}));
    message('原文补录已保存，证据与清单已更新。', 'success');
  });
}

function enterPlan() {
  readInputs();
  confirmed = true;
  message();
  go(1);
}

steps.forEach((button, index) => {
  button.onclick = () => {
    try { if (index !== 1 || confirmed) { message(); go(index); } }
    catch (error) { message(error.message, 'error'); }
  };
});
for (const id of ['caseId', 'caseType']) byId(id).oninput = () => {
  confirmed = false; plan = null; drawPlan(); syncControls();
};
async function classify() {
  confirmed = false;
  plan = null;
  drawPlan();
  byId('caseBasis').textContent = '正在识别…';
  message('正在依据卷宗片段识别案由…', 'working');
  try {
    const result = await request('/case-type', {units: source.units});
    const citation = result.citation;
    byId('caseType').value = result.type;
    byId('caseBasis').textContent = citation
      ? result.basis + ' · ' + result.type + '｜' + citation.document + ' · ' + citation.ref + '：“' + citation.quote + '”'
      : result.basis;
    message(result.type ? '请核对案由，确认后进入任务拆解。' : '案由待核，请结合原件填写后确认。', 'success');
  } catch (error) {
    byId('caseBasis').textContent = '识别未完成，可重试或人工核定案由。';
    throw error;
  }
}
onClick('classify', () => perform('正在识别案由…', classify));
onClick('loadSample', () => perform('正在载入示例…', async () => {
  loadDraft(sample(byId('sampleType').value));
  await classify();
}));
onClick('downloadSource', () => {
  readInputs(false);
  download(JSON.stringify({case: source, issues}, null, 2), source.id + '.json', 'application/json');
});

async function importFiles(files) {
  const names = new Set();
  for (const file of files) {
    const name = file.name.normalize('NFC').toLowerCase();
    if (names.has(name)) throw Error('所选文件存在同名材料，请先重命名以便准确引用：' + file.name);
    names.add(name);
    if (file.size > 64 * 1024 * 1024) throw Error(file.name + ' 超过单个文件 64 MiB 的限制。');
    if (!file.size) throw Error(file.name + ' 是空文件。');
  }

  // 成功解析整批后才切换案件；任一文件出错时，保留当前草稿和既有校对。
  const units = [], warnings = [], pendingFiles = new Map(), pdfSources = Object.create(null), sealSources=Object.create(null);
  for (const [i, file] of files.entries()) {
    message('正在解析 ' + (i + 1) + '/' + files.length + ' · ' + file.name + '…', 'working');
    try {
      const result = await request('/import/document?filename=' + encodeURIComponent(file.name), file);
      if (result.format === 'json' && has(result, 'dossier')) {
        if (files.length !== 1) throw Error('该 JSON 保存了整份工作台卷宗，请与其他文件分开导入。');
        loadDraft(parseDossier(result.dossier), true);
        await classify();
        return;
      }
      if (!['docx', 'doc', 'pdf', 'json'].includes(result.format))
        throw Error('导入接口版本不匹配，请使用新版工作台启动窗口显示的网址。');
      const parsed = parseUnits(result.units);
      if(result.seal_detection){
        sealSources[result.document]=result.seal_detection.key;
        sealCache.set(result.seal_detection.key,result.seal_detection);
      }
      if (!text(result.document) || !parsed.every(unit => unit.document === result.document) ||
          !Array.isArray(result.warnings) || !result.warnings.every(text))
        throw Error('解析服务返回的材料名或提示格式无效。');
      if (pendingFiles.has(result.document)) throw Error('与另一份材料的名称重复，请重命名后一起导入。');
      if (result.format === 'pdf') {
        parsePdfSources({[result.document]: result.pdf_source}, parsed);
        pdfSources[result.document] = result.pdf_source;
      }
      pendingFiles.set(result.document, {file, format: result.format, url: null});
      for (const unit of parsed) units.push(unit);
      for (const warning of result.warnings) warnings.push(result.document + ' · ' + warning);
    } catch (error) {
      throw Error(file.name + '：' + error.message);
    }
  }
  loadDraft({case: {id: '导入-' + randomId(), type: '', units, import_warnings: warnings, import_edits: [],
    pdf_sources: pdfSources,seal_sources:sealSources},
    issues: []}, true, pendingFiles);
  await classify();
}

byId('caseFile').onchange = () => {
  const files = Array.from(byId('caseFile').files);
  if (!files.length) return;
  perform('正在读取卷宗文件…', () => importFiles(files))
    .catch(() => {}).finally(() => { byId('caseFile').value = ''; });
};
onClick('goPlan', enterPlan);
onClick('generatePlan', () => perform('正在调用模型拆解任务…', async () => {
  const data = await request('/plan', {case: source});
  plan = data.plan;
  drawPlan();
  message('任务计划已通过校验，可开始审查。', 'success');
}));
onClick('runReview', () => perform('正在分块摘录、核对证据并生成清单…', async () => {
  byId('openCaseId').value = source.id;
  displaySnapshot(await request('/review', {case: source, plan, expected_revision: 0}));
  go(2);
  const cards = snapshot.board.cards.length;
  message(cards ? '已生成 ' + cards + ' 张证据卡，请核对归类及待核页段。'
    : '本次未形成证据卡，请核对摘录进度、待证事实及原文。', cards ? 'success' : '');
}));
function openSavedCase(issueId) { return perform('正在读取已保存的案件…', async () => {
  const id = byId('openCaseId').value.trim();
  if (!id) throw Error('请填写已保存的案件编号。');
  const saved = await request('/cases/' + encodeURIComponent(id) + '?include_source=true');
  setOriginals();
  source = saved.source_case;
  displaySnapshot(saved);
  drawMaterials();
  go(2);
  if (issueId && saved.board.issues[issueId]) {
    const selector = byId('boardContent').querySelector('label select');
    selector.value = issueId;
    selector.dispatchEvent(new Event('change'));
    byId('boardContent').scrollIntoView();
  }
  message(source ? '已打开保存的审查结果。' : '已打开旧版案件，可查看原文、调整归类和导出清单。', 'success');
}); }
onClick('openCase', () => openSavedCase());
onClick('goReport', () => perform('正在读取本案审查清单…', async () => {
  const data = await request('/report', {case_id: snapshot.case_id, expected_revision: snapshot.revision});
  snapshot.report = data.report;
  renderReport(byId('reportContent'), data.report, snapshot.report_layout,openSeal);
  go(3);
  message();
}));
onClick('downloadReport', () => perform('正在导出审查报告…', async () => {
  const text = await request('/report', {case_id: snapshot.case_id, expected_revision: snapshot.revision, format: 'markdown'}, true);
  download(text, snapshot.case_id+'-证据审查报告-v'+snapshot.revision+'.md', 'text/markdown;charset=utf-8');
  message('报告已导出。', 'success');
}));

for (const [id,format] of [['exportWord','docx'],['exportPdf','pdf']]) {
  onClick(id,() => perform('正在排版并导出报告…',async () => {
    const data = await request('/report/export?' + new URLSearchParams({case_id:snapshot.case_id,
      expected_revision:snapshot.revision,format}),undefined,'blob');
    download(data,snapshot.case_id+'-证据审查报告-v'+snapshot.revision+'.'+format,data.type);
    message('报告已导出。','success');
  }));
}
onClick('printReport',() => window.print());
drawPlan();
go(0);
const requestedCase = new URLSearchParams(location.hash.slice(1));
if (requestedCase.get('case')) {
  byId('openCaseId').value = requestedCase.get('case');
  openSavedCase(requestedCase.get('issue')).then(() => {
    if (requestedCase.get('step') === '4') go(3);
  }).catch(() => {});
}
request('/health').then(health => {
  byId('healthState').textContent = health.model.configured ? '模型已配置' : '模型待配置';
}).catch(() => { byId('healthState').textContent = '服务未连接'; });
