// 这些键对应 Python 模型，页面上的字段、按钮和状态均使用中文。
const fields = {
  speaker: '陈述人', actor: '行为人', action: '行为', target: '对象',
  time_text: '时间', place_text: '地点', amount_text: '金额'
};
const columns = {
  defendant: '被告证据', plaintiff: '原告证据', conflict: '矛盾证据', review: '待核证据'
};

function el(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}
function button(text, action, className = 'secondary') {
  const control = el('button', text, className);
  control.type = 'button';
  control.addEventListener('click', action);
  return control;
}
function label(text, control) {
  const field = el('label', null, 'field');
  field.append(el('span', text), control);
  return field;
}
function select(options) {
  const list = el('select');
  for (const [value, name] of options) list.add(new Option(name, value));
  return list;
}
function details(title) {
  const item = el('details', null, 'entry');
  item.append(el('summary', title));
  return item;
}
function locationOf(source) {
  return source.document + ' · ' + source.ref;
}
function excerpt(source) {
  const section = el('div');
  section.append(el('p', locationOf(source) + ' · ' + source.kind, 'meta'),
                 el('blockquote', source.quote || '原文待核'));
  return section;
}

// 原生对话框提供键盘操作和焦点管理。仅在保存成功后关闭，出错保留现场。
function editor(title, source, submitLabel, build) {
  const dialog = el('dialog', null, 'review-dialog');
  dialog.setAttribute('aria-label', title);
  const form = el('form', null, 'rows');
  form.append(el('h3', title), excerpt(source));
  const reviewer = el('input');
  const reason = el('textarea');
  reviewer.required = reason.required = true;
  reason.rows = 2;
  const save = build(form);
  form.append(label('复核人', reviewer), label('修改理由', reason));
  const feedback = el('p', '', 'notice');
  feedback.setAttribute('role', 'status');
  feedback.hidden = true;
  const submit = el('button', submitLabel, 'primary');
  submit.type = 'submit';
  const cancel = button('取消', () => dialog.close());
  const controls = el('div', null, 'controls');
  controls.append(cancel, submit);
  form.append(feedback, controls);
  let inFlight = false;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (inFlight) return;
    inFlight = true;
    submit.disabled = cancel.disabled = true;
    feedback.hidden = false;
    feedback.textContent = '正在保存…';
    try {
      if (!reviewer.value.trim() || !reason.value.trim()) throw Error('请填写复核人和修改理由。');
      await save({reviewer: reviewer.value.trim(), reason: reason.value.trim()});
      dialog.close();
    } catch (error) {
      feedback.setAttribute('role', 'alert');
      feedback.textContent = error.message || '保存失败，请重试。';
    } finally {
      inFlight = false;
      submit.disabled = cancel.disabled = false;
    }
  });
  dialog.addEventListener('cancel', event => { if (inFlight) event.preventDefault(); });
  dialog.addEventListener('close', () => dialog.remove(), {once: true});
  dialog.append(form);
  document.body.append(dialog);
  dialog.showModal();
}

function existingRecords(extraction, source) {
  // 接口采用“替换此原页的全部摘录”语义。先按后端的正文顺序找到主锚点，
  // 留下同页已有事件及其所有词义提及，再添加一条，避免异页摘录串入。
  const latest = extraction.corrections.filter(edit => edit.evidence_id === source.id).at(-1);
  const refOrder = new Map();
  for (const block of extraction.log) {
    if (block.document !== source.document) continue;
    for (const ref of block.refs) if (!refOrder.has(ref)) refOrder.set(ref, refOrder.size);
  }
  const previous = latest ? latest.after : extraction.overview.statements.filter(event => {
    if (event.document !== source.document) return false;
    const refs = event.display_quotes.map(quote => quote.ref);
    return refs.sort((a, b) => refOrder.get(a) - refOrder.get(b))[0] === source.ref;
  });
  return previous.map(event => {
    const record = {citations: event.citations, mentions: event.mentions.map(({id, ...mention}) => mention)};
    for (const key of Object.keys(fields)) record[key] = event[key] ?? null;
    return record;
  });
}

function addCorrection(snapshot, source, onCorrect) {
  editor('补录原句', source, '保存并重新审查', form => {
    form.append(el('p', '逐字填写原句中的字段。保留原句中的否认、转述和不确定表述。', 'caption'));
    const inputs = {};
    for (const [key, name] of Object.entries(fields)) {
      const input = el('input');
      input.required = key === 'action';
      inputs[key] = input;
      form.append(label(name + (input.required ? '（必填）' : '（选填）'), input));
    }
    return async audit => {
      const event = {citations: [{ref: source.ref, quote: source.quote}], mentions: []};
      for (const [key, input] of Object.entries(inputs)) {
        event[key] = input.value.trim() || null;
        if (event[key] && !source.quote.includes(event[key])) throw Error(fields[key] + '须逐字取自当前原文。');
      }
      if (!event.action) throw Error('请从原文摘录行为。');
      const records = existingRecords(snapshot.extraction, source);
      if (records.some(old => Object.keys(fields).every(key => old[key] === event[key]) &&
                              old.citations.some(c => c.ref === source.ref && c.quote === source.quote)))
        throw Error('该条摘录已经存在。');
      await onCorrect({case_id: snapshot.case_id, document: source.document, ref: source.ref,
                       records: [...records, event], ...audit});
    };
  });
}

export function renderExtraction(container, snapshot, onCorrect) {
  const extraction = snapshot.extraction;
  const sources = Object.values(extraction.evidence);
  const statuses = new Map();
  for (const block of extraction.log) {
    for (const ref of block.refs) statuses.set(JSON.stringify([block.document, ref]), block.status);
  }
  const search = el('input');
  search.type = 'search';
  search.placeholder = '材料名、页段或原文关键词';
  const resultCount = el('p', '', 'meta');
  const list = el('div', null, 'rows');
  const more = button('显示更多页段', () => { limit += 20; draw(); });
  let limit = 20;
  function draw() {
    list.replaceChildren();
    const query = search.value.trim().toLocaleLowerCase();
    const matches = sources.filter(s => (locationOf(s) + ' ' + s.quote).toLocaleLowerCase().includes(query));
    resultCount.textContent = matches.length + ' 个原文页段 · 全案 ' + extraction.overview.statements.length + ' 条摘录';
    for (const source of matches.slice(0, limit)) {
      const item = details(locationOf(source));
      const status = statuses.get(JSON.stringify([source.document, source.ref])) || '上下文';
      item.append(el('p', source.kind + ' · ' + status, 'meta'), el('blockquote', source.quote || '原文待核'));
      for (const index of source.event_indices) {
        const event = extraction.overview.statements[index];
        if (!event) continue;
        const entries = Object.entries(fields).filter(([key]) => event[key]);
        if (entries.length) item.append(el('p', entries.map(([k, name]) => name + '：' + event[k]).join('　')));
      }
      if (onCorrect && source.is_body && source.quote.trim() && ['答', '陈述', '记录'].includes(source.kind))
        item.append(button('补录原句', () => addCorrection(snapshot, source, onCorrect)));
      list.append(item);
    }
    if (!matches.length) list.append(el('p', '没有匹配的原文页段。', 'quiet'));
    more.hidden = matches.length <= limit;
  }
  search.addEventListener('input', () => { limit = 20; draw(); });
  const overview = el('section', null, 'rows');
  const summaries = extraction.overview.event_summaries || [];
  if (summaries.length) {
    overview.append(el('h4', '已摘录的事件'));
    for (const event of summaries.slice(0, 3)) {
      const item = el('div', null, 'entry');
      item.append(el('p', event.text), el('p', event.document + ' · ' + event.citations.map(c => c.ref).join('、'), 'meta'));
      overview.append(item);
    }
    if (summaries.length > 3) overview.append(el('p', '其余摘录可在下方对应页段查看。', 'caption'));
  }
  container.replaceChildren(overview, label('查找原文', search), resultCount, list, more);
  draw();
}

function moveEditor(snapshot, card, origin, target, onMove, newCard = false) {
  const board = snapshot.board;
  const source = board.evidence[card.evidence_id];
  editor(newCard ? '关联原文' : '调整证据归类', source, '保存调整', form => {
    form.append(el('p', '当前争点 · ' + board.issues[card.issue_id].label, 'meta'));
    const otherIssues = Object.values(board.issues).filter(issue => issue.id !== card.issue_id);
    const choices = [...Object.entries(columns), ['unattributed', '提交方待核'],
                     ['support', '支持该待证事实'], ['oppose', '反驳该待证事实'], ['unknown', '证明方向待核']];
    if (card.conflicts_with.length) choices.push(['clear_conflict', '解除冲突关系']);
    if (card.concern) choices.push(['clear_review', '解除来源待核标记']);
    if (!newCard && otherIssues.length) choices.push(['reassign', '改挂到其他争点']);
    const action = select(choices);
    action.value = target || origin || 'unknown';
    const issue = select(otherIssues.map(item => [item.id, item.label]));
    const issueField = label('目标争点', issue);
    const peers = select(Object.values(board.evidence)
      .filter(row => row.id !== source.id && row.quote.trim())
      .map(row => [row.id, locationOf(row) + ' · ' + row.quote.slice(0, 40)]));
    peers.multiple = true;
    peers.size = Math.min(4, Math.max(2, peers.options.length));
    for (const option of peers.options) option.selected = card.conflicts_with.includes(option.value);
    const peerField = label('冲突对照原文（可多选）', peers);
    function update() {
      peerField.hidden = action.value !== 'conflict';
      peers.required = !peerField.hidden;
      issueField.hidden = action.value !== 'reassign';
    }
    action.addEventListener('change', update);
    form.append(label('目标归类', action), issueField, peerField);
    update();
    // 相同操作重发沿用编号；如果用户改了目标或理由，使用新的操作编号。
    let previous = '', moveId;
    return async audit => {
      const payload = {case_id: snapshot.case_id, expected_revision: snapshot.revision,
                       issue_id: card.issue_id, evidence_id: source.id, ...audit};
      if (action.value === 'reassign') payload.to_issue_id = issue.value;
      else {
        payload.column = action.value;
        if (action.value === 'conflict') {
          payload.peers = Array.from(peers.selectedOptions, option => option.value);
          if (!payload.peers.length) throw Error('请选择至少一处冲突对照原文。');
        }
      }
      const key = JSON.stringify(payload);
      if (key !== previous) {
        moveId = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,'0')).join('');
        previous = key;
      }
      await onMove({...payload, move_id: moveId});
    };
  });
}

function originalPicker(snapshot, actions) {
  const history = Object.values(snapshot.report_matches || {});
  const first = history[0];
  const same = first && history.every(m => m.source_case_id === first.source_case_id &&
    m.source_revision === first.source_revision && m.document === first.document);
  const match = snapshot.report_original || (same && first);

  const panel = details(snapshot.report_original ? '全案核对原卷 · ' + match.document : '选择同案原卷，核对全案');
  if (match) panel.append(el('p', match.docket + ' · 案件 ' + match.source_case_id + ' · 原卷版本 ' + match.source_revision, 'meta'));

  let loaded = false;
  panel.addEventListener('toggle', async () => {
    if (!panel.open || loaded) return;
    loaded = true;
    const state = el('p', '正在查找相同案号的原卷…', 'meta');
    panel.append(state);
    try {
      const choices = await actions.originals();
      if (!choices.length) {
        state.textContent = '未找到案号可对应的原卷。请先导入并审查一审证据卷，再到此处关联。';
        state.removeAttribute('role');
        return;
      }
      state.remove();
      const picker = select(choices.map((s, i) => [i, s.document + ' · ' + s.case_id + ' · 版本 ' + s.revision]));
      picker.setAttribute('aria-label', '同案原卷');
      const previous = choices.findIndex(s => s.case_id === match?.source_case_id && s.document === match?.document && s.revision === match?.source_revision);
      if (previous >= 0) picker.value = String(previous);
      else if (choices.length > 1) picker.selectedIndex = -1;
      const run = button('用所选原卷核对全部待证事实', async () => {
        run.disabled = true;
        try { await actions.classify(choices[Number(picker.value)]); }
        catch (error) { state.textContent = error.message; panel.append(state); }
        finally { run.disabled = false; }
      });
      run.disabled = picker.selectedIndex < 0;
      picker.addEventListener('change', () => { run.disabled = picker.selectedIndex < 0; });
      panel.append(label('同案原卷', picker), run);
    } catch (error) { state.textContent = error.message; loaded = false; }
  });
  return panel;
}


export function renderBoard(container, snapshot, onMove, actions) {
  const board = snapshot.board;
  const groups = Object.values(board.issues);
  const byIssue = select(groups.map(issue => [issue.id, issue.label]));
  byIssue.dataset.issues = 'true';
  const selected = container.dataset.caseId === snapshot.case_id && container.querySelector('select[data-issues]')?.value;
  if (selected && board.issues[selected]) byIssue.value = selected;
  container.dataset.caseId = snapshot.case_id;
  const body = el('div');
  const cardIndex = new Map(board.cards.map(c => [JSON.stringify([c.issue_id, c.evidence_id]), c]));
  let dragged = null;
  function draw() {
    body.replaceChildren();
    if (snapshot.match_warnings?.[byIssue.value]) body.append(el('p',snapshot.match_warnings[byIssue.value],'notice'));
    // 抽取成功的页段也可能没有模型建议。允许人工把页段首次关联到争点。
    const available = Object.values(board.evidence).filter(row => row.quote.trim() &&
      !cardIndex.has(JSON.stringify([byIssue.value, row.id])));
    if (available.length) {
      const add = details('关联其他原文');
      add.addEventListener('toggle', () => {
        if (!add.open || add.childElementCount > 1) return;
        const pick = select(available.map(row => [row.id, locationOf(row) + ' · ' + row.kind]));
        add.append(label('选择原文页段', pick), button('选择归类', () => {
          const card = {issue_id: byIssue.value, evidence_id: pick.value, conflicts_with: []};
          moveEditor(snapshot, card, null, null, onMove, true);
        }));
      });
      body.append(add);
    }
    const issueId = byIssue.value;
    const finding = snapshot.report.findings.find(r => r.issue_id === issueId);
    const reviewActions = el('div', null, 'controls');
    reviewActions.append(button('人工复核要件', () => {
      editor('人工复核要件', {document: '待证事实', ref: issueId, kind: '审查', quote: board.issues[issueId].label},
        '保存复核意见', form => {
          const status = select(['已获充分支撑','支撑不足','因证据能力问题不予采信'].map(x => [x,x]));
          if (finding?.status) status.value = finding.status;
          const cards = board.cards.filter(c => c.issue_id === issueId);
          const refs = select(cards.map(c => [c.evidence_id, locationOf(board.evidence[c.evidence_id]) + ' · ' + board.evidence[c.evidence_id].quote.slice(0,45)]));
          refs.multiple = true;
          for (const opt of refs.options) opt.selected = finding?.decision_evidence_ids?.includes(opt.value);
          form.append(label('三档判定',status),label('依据原文（可多选）',refs));
          return audit => actions.decide({issue_id:issueId,status:status.value,
            evidence_ids:Array.from(refs.selectedOptions,o => o.value),...audit});
        });
    }));
    function supplementEditor(record) {
      editor('复核补证事项',{document:'待证事实',ref:issueId,kind:'补证',quote:board.issues[issueId].label},'保存补证意见',form => {
        const text = el('textarea');
        text.required = true;
        text.value = record?.notes[0] || '';
        const status = select(['待补充','已补充','无需补充'].map(x => [x,x]));
        if (record && ['待补充','无需补充','已补充'].includes(record.state)) status.value = record.state;
        form.append(label('补证事项',text),label('处理状态',status));
        return audit => actions.supplement({issue_id:issueId,task_id:record?.task_id || 'manual',status:status.value,text:text.value.trim(),...audit});
      });
    }
    const groups = snapshot.review_rows[issueId];
    if (!groups.supplement.some(r => r.task_id === 'manual')) reviewActions.append(button('登记补证事项', () => supplementEditor()));
    body.append(reviewActions);
    const sourceTitles = {navigation:'案件概述与目录',investigation:'侦查文书',notice:'鉴定意见通知书',interrogation:'讯问笔录',interview:'询问笔录',other_source:'其他已定位文书'};
    for (const [key,title] of Object.entries({...sourceTitles,defendant:'被告证据',plaintiff:'原告证据',conflict:'矛盾证据',review:'已有材料待核',supplement:'待补充'})) {
      const records = groups[key];
      if (!records || (!records.length && (key in sourceTitles || ('investigation' in groups && ['plaintiff','defendant'].includes(key))))) continue;
      const sourceColumn = key in sourceTitles;
      const section = el('section',null,'review-section');
      section.dataset.column = key;
      const active = key === 'supplement' ? records.filter(r => !['已补充','无需补充'].includes(r.state)).length : records.length;
      section.append(el('h4',title + ' · ' + active));
      const table = el('table');
      const head = table.createTHead().insertRow();
      for (const text of ['编号','材料／事项','原文与依据定位','审查意见','人工审核']) head.append(el('th',text));
      const tbody = table.createTBody();
      if (!records.length) {
        const cell = tbody.insertRow().insertCell();
        cell.colSpan = 5;
        cell.textContent = '暂无记录';
      }
      records.forEach((record,index) => {
        const tr = tbody.insertRow();
        tr.insertCell().textContent = String(index + 1);
        tr.insertCell().append(el('strong',record.state),el('p',record.title));
        const sources = tr.insertCell();
        for (const source of [...record.originals,...record.sources]) {
          const detail = details((source.title ? source.title+' · ' : '') + source.ref);
          detail.append(el('p',source.document,'meta'),el('blockquote',source.quote));
          if (source.original && source.original !== source.quote) {
            const context = details('查看原卷整段');
            context.append(el('blockquote',source.original));
            detail.append(context);
          }
          sources.append(detail);
        }
        if (!sources.childElementCount) sources.textContent = '争点补证记录';
        tr.insertCell().textContent = record.notes.join('\n') || record.state;
        const act = tr.insertCell();
        if (record.supplement) act.append(button('修改补证事项', () => supplementEditor(record)));
        for (const eid of record.ids) {
          const card = cardIndex.get(JSON.stringify([issueId,eid]));
          act.append(button(record.ids.length === 1 ? '调整归类' : '调整 · '+board.evidence[eid].ref,
            () => moveEditor(snapshot,card,sourceColumn ? card.direction : key,null,onMove)));
          if (record.ids.length === 1) {
            tr.draggable = true;
            tr.addEventListener('dragstart', e => {dragged = {card,origin:key}; e.dataTransfer.setData('text/plain',eid);});
            tr.addEventListener('dragend', () => {dragged = null;});
          }
        }
      });
      section.addEventListener('dragover',e => {if (dragged && !sourceColumn && key !== 'supplement') e.preventDefault();});
      section.addEventListener('drop',e => {
        if (!dragged || sourceColumn || key === 'supplement') return;
        e.preventDefault();
        moveEditor(snapshot,dragged.card,dragged.origin,key,onMove);
        dragged = null;
      });
      const scroll = el('div',null,'review-scroll');
      scroll.append(table);
      section.append(scroll);
      body.append(section);
    }
  }
  byIssue.addEventListener('change', draw);
  const panels = [];
  if (actions && board.cards.some(c => board.filing_sources?.[c.evidence_id]?.secondary))
    panels.push(originalPicker(snapshot, actions));
  container.replaceChildren(label('当前待证事实', byIssue), ...panels, body);
  if (groups.length) draw();
  else body.append(el('p', '本案尚无待证事实。', 'quiet'));
}

export function renderReport(container, report, view, openSeal) {
  container.replaceChildren();
  const paper = el('article',null,'report-paper');
  paper.append(el('h1',view.title),el('p',[view.docket,view.case_type,'案件 '+view.case_id,'版本 '+view.revision].filter(Boolean).join('　'),'paper-meta'));
  for (const block of view.blocks) {
    if (block.heading) paper.append(el('h2',block.heading));
    else if (block.text) paper.append(el('p',block.text));
    else {
      if (block.title) paper.append(el('h3',block.title));
      const table = el('table');
      if (block.widths) {
        const cols = table.appendChild(el('colgroup'));
        for (const width of block.widths) cols.appendChild(el('col')).style.width = width + '%';
      }
      const header = table.createTHead().insertRow();
      for (const name of block.headers) header.append(el('th',name));
      const body = table.createTBody();
      for (const [index,values] of block.rows.entries()) {
        const row = body.insertRow();
        for (const value of values) row.insertCell().textContent = value;
        const seal=block.seal_targets?.[index];
        if(seal && openSeal){
          const button=el('button','查看原页','secondary');
          button.dataset.seal=seal.id;button.onclick=()=>openSeal(seal);
          row.cells[1].append(button);
        }
      }
      if (!block.rows.length) {
        const cell = body.insertRow().insertCell();
        cell.colSpan = block.headers.length;
        cell.textContent = '暂无记录';
      }
      paper.append(table);
    }
  }
  const appendix = details('回查审查清单所引原文');
  appendix.addEventListener('toggle',() => {
    if (appendix.open && appendix.childElementCount === 1) {
      const content = el('div');
      renderCitations(content,report);
      appendix.append(content);
    }
  });
  container.append(paper,appendix);
}

function renderCitations(container, report) {
  const groups = [['逐项意见', report.findings], ...Object.entries(report.problems),
                  ['待补证据与补强方向', report.supplements], ['原文待核标记', report.pending]];
  container.replaceChildren();
  if (report.import_warnings?.length || report.import_reviewed_refs?.length) {
    const info = details('原件导入与校对说明');
    for (const warning of report.import_warnings || []) info.append(el('p', warning));
    for (const source of report.import_reviewed_refs || [])
      info.append(el('p', locationOf(source) + ' · 此处引用使用人工校对稿。'));
    container.append(info);
  }
  for (const [name, rows] of groups) {
    const section = el('section', null, 'rows');
    section.append(el('h3', name));
    if (!rows.length) section.append(el('p', '本次清单无条目。', 'quiet'));
    for (const row of rows) {
      const article = el('article', null, 'entry');
      article.append(el('h4', row.label), el('p', row.text));
      if (row.review_state) article.append(el('p', [row.status, row.review_state].filter(Boolean).join(' · '), 'meta'));
      const notes = new Map((row.source_statements || []).map(s => [s.evidence_id, s.verification_note]));
      for (const id of row.evidence_ids) {
        const source = report.evidence[id];
        const citation = details('查看原文 · ' + locationOf(source));
        citation.append(el('blockquote', source.quote));
        if (notes.get(id)) citation.append(el('p', notes.get(id), 'notice'));
        article.append(citation);
      }
      section.append(article);
    }
    container.append(section);
  }
  for (const [title, scope] of [['已检查材料', report.checked_scope], ['未完成处理的原页', report.unread_scope]]) {
    const section = details(title + ' · ' + scope.length + ' 组');
    for (const row of scope) section.append(el('p', row.document + ' · ' + row.refs.join('、') + ' · ' + row.status));
    container.append(section);
  }
}
