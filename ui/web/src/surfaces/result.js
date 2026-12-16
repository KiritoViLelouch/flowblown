import { angleLabel, bindResult, candidateFailure, clarifyNoneTarget, failureMarkup, manualizeResult } from '../additions/result-data.js';
import { action, displayCandidates, escape, fragment, targetOf } from './shared.js';

function liveMarkup(kit, model, target) {
  const { I, t, liveResult } = kit;
  const { frame, slot, skel } = liveResult;
  const ready = model.candidates.filter(candidate => candidate.status === 'ready').length;
  const generating = model.state === 'generating';
  const completed = model.candidates.filter(candidate => candidate.status === 'ready' && candidate.iteration !== 'updating').length;
  const selected = model.candidates[model.sel ?? 0];
  const label = generating
    ? t(`Optimizing · ${completed} of ${model.candidates.length} ready`, `优化中 · ${model.candidates.length} 个中已完成 ${completed} 个`)
    : t(`${ready} candidates · ${model.candidates.length - ready} failed`, `${ready} 个候选 · ${model.candidates.length - ready} 个失败`);
  const rows = model.candidates.map((candidate, index) => {
    const name = `<span class="t-caption mono" style="font-size:11px">· ${escape(candidate.model)}</span>`;
    if (candidate.status === 'ready') {
      return slot(index + 1, `<div>${kit.code(escape(candidate.text))}</div>`, (model.candidates.length > 1 ? kit.chip(angleLabel(kit, candidate.style), 'neutral') : '') + name,
        index === model.sel ? 'on' : '');
    }
    if (candidate.status === 'failed' || candidate.status === 'timeout') {
      const detail = candidate.status === 'timeout'
        ? t('This candidate couldn’t be generated — the model didn’t reply in time.', '这一条候选未能生成：模型未在时限内响应。')
        : t('This candidate could not be generated.', '此候选生成失败。');
      const failure = candidateFailure(kit, candidate, index);
      return `<div class="cand failed"><span class="idx">${index + 1}</span><div class="body" data-model-entry="${index}">
        ${failure || `<div>${detail}</div><div class="meta">${name}</div>`}</div></div>`;
    }
    const streaming = candidate.status === 'streaming';
    const content = streaming ? `<div class="stream">${kit.code(escape(candidate.text))}<span class="tcaret"></span></div>` : skel();
    const status = streaming ? t('Writing…', '生成中…') : t('Waiting for the model', '等待模型响应');
    return slot(index + 1, content, `<span class="t-caption">${status}</span>` + name, 'pending');
  });
  const guard = model.live ? '<span class="guard neutral"></span>' : selected?.guard === 'checking'
    ? `<span class="guard neutral muted-g">${I('shield')}${t('Checking…', '检查中…')}</span>`
    : selected?.guard === 'warn'
      ? `<span class="guard warn">${I('shield')}${t('Review intent · 1', '核对意图 · 1')}</span>`
      : `<span class="guard neutral">${I('shield')}${t('No issues found', '未发现问题')}${I('chevron-down', 's14')}</span>`;
  const stop = generating ? `<button class="btn ghost sm" data-act="stop">${I('close')}${t('Stop', '停止')}</button>` : '';
  let bar = kit.actbar({ canReplace: model.can_replace, copied: model.copied, guard: ready ? guard + stop : stop, edit: !!ready });
  if (!ready) bar = bar.replace(/<button class="btn (primary|secondary) sm copy"/, '<button disabled class="btn secondary sm copy"');
  return frame(label, generating, `<div class="cands plate">${rows.join('')}</div>${kit.targetRow(target, false)}`, bar, model.width ?? 456);
}

export function result(kit, model) {
  const { state, original, candidates, can_replace, target, ...options } = model;
  const count = candidates?.length ?? options.count;
  displayCandidates(kit, model);
  const adaptedTarget = target === undefined ? undefined : targetOf(target);
  if (count === 1 && candidates) {
    options.styleF = options.detailF = 'all';
  }
  const live = candidates && ['generating', 'partial'].includes(state);
  let html;
  if (live) html = liveMarkup(kit, model, adaptedTarget);
  else if (state === 'copyfail' && candidates) {
    const failed = fragment(kit.resultState('copyfail'));
    const replacement = failed.querySelector('.copy.fail').outerHTML;
    html = kit.result({ ...options, count, marks: false, target: adaptedTarget })
      .replace(/<button class="btn (primary|secondary) sm copy"[^>]*>[\s\S]*?<\/button>/, replacement);
  } else if (model.live && state && state !== 'ready') html = failureMarkup(kit, model);
  else if (state && state !== 'ready') html = kit.resultState(state, options);
  else html = kit.result({ ...options, count, marks: false, target: adaptedTarget });
  const root = fragment(html);
  if (live) {
    for (const [index, candidate] of model.candidates.entries()) {
      if (candidate.status === 'ready') root.querySelectorAll('.cand')[index].dataset.cand = String(index);
    }
  }
  if (can_replace === false) {
    for (const button of root.querySelectorAll('[data-act="replace"]')) {
      button.disabled = true;
      button.setAttribute('aria-disabled', 'true');
      button.classList.replace('primary', 'secondary');
      if (!button.title) button.title = kit.t('Select text and click Use selection first', '请先选中文本并点击“使用选中文本”');
    }
    const copy = root.querySelector('.copy:not(.done):not(.fail)');
    copy?.classList.replace('secondary', 'primary');
  }
  action(root, '[data-act="use-selection"]', 'use_selection');
  action(root, '[data-act="clear-filters"]', 'clear_filters');
  action(root, '[data-act="style-menu"]', 'style_menu');
  action(root, '.result-head button[aria-label="Expand"]', 'review');
  action(root, '.guard', 'review', { mode: 'guard' });
  action(root, '.result-head button[aria-label="Close"]', 'dismiss');
  action(root, '.actbar .copy:not(.done)', 'copy');
  action(root, '.actbar [aria-label="Edit"]', 'edit');
  for (const candidate of root.querySelectorAll('[data-cand]')) {
    const args = { index: Number(candidate.dataset.cand) };
    candidate.dataset.act = 'select_candidate';
    candidate.dataset.args = JSON.stringify(args);
    action(candidate, '.tools', 'copy', args);
  }
  for (const [index, value] of ['all', 'Concise', 'Detailed'].entries()) {
    action(root, `.detail-seg button:nth-child(${index + 1})`, 'set_filter', { detail: value });
  }
  if (model.live) bindResult(kit, root, model);
  if (model.manual) manualizeResult(kit, root);
  else clarifyNoneTarget(kit, root);
  if (model.style_menu) {
    const filter = fragment(kit.styleMenu(options.styleF, count));
    for (const item of filter.querySelectorAll('[data-style]')) {
      if (model.live && item.dataset.style !== 'all') {
        item.querySelector('.grow').textContent = angleLabel(kit, item.dataset.style);
      }
      item.dataset.act = 'set_filter';
      item.dataset.args = JSON.stringify({ style: item.dataset.style });
    }
    if (model.live) root.querySelector('.result-bar')?.after(filter);
    else root.append(filter);
  }
  return root;
}
