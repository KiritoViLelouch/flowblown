import { angleLabel, bindClipboardRecovery, bindResult, candidateFailure, clarifyNoneTarget, failureMarkup, manualizeResult } from '../additions/result-data.js';
import { mountCandidateVoice } from '../additions/candidate-voice.js';
import { addCandidateCopyHint, markCandidateGesture } from '../additions/candidate-gesture.js';
import { action, displayCandidates, escape, fragment, targetOf } from './shared.js';

function liveMarkup(kit, model, target) {
  const { I, t, liveResult } = kit;
  const { frame, slot, skel } = liveResult;
  const ready = model.candidates.filter(candidate => candidate.status === 'ready').length;
  const failed = model.candidates.filter(candidate => ['failed', 'timeout'].includes(candidate.status)).length;
  const generating = model.state === 'generating';
  const completed = model.candidates.filter(candidate => candidate.status === 'ready' && candidate.iteration !== 'updating').length;
  const selected = model.candidates[model.sel ?? 0];
  const label = generating
    ? t(`Optimizing · ${completed} of ${model.candidates.length} ready`, `优化中 · ${model.candidates.length} 个中已完成 ${completed} 个`)
    : model.state === 'cancelled' ? t('Generation ended', '生成已结束')
    : failed ? t(`${ready} candidates · ${failed} failed`, `${ready} 个候选 · ${failed} 个失败`)
    : t(`${ready} candidates`, `${ready} 个候选`);
  const rank = { ready: 0, streaming: 1, waiting: 1, queued: 1, failed: 2, timeout: 2, cancelled: 2 };
  const visible = model.candidates.map((candidate, index) => ({ candidate, index })).filter(({ candidate }) =>
    (!model.styleF || model.styleF === 'all' || model.styleF === candidate.style) &&
    (!model.detailF || model.detailF === 'all' || model.detailF === candidate.detail));
  const visibleReady = visible.some(({ candidate }) => candidate.status === 'ready');
  const rows = visible.sort((a, b) => rank[a.candidate.status] - rank[b.candidate.status]).map(({ candidate, index }) => {
    const name = `<span class="t-caption mono" style="font-size:11px">· ${escape(candidate.model)}</span>`;
    if (candidate.status === 'ready') {
      const style = model.candidates.length > 1 ? kit.chip(angleLabel(kit, candidate.style), 'neutral') : '';
      return `<div class="cand ${index === model.sel ? 'on' : ''}" data-cand="${index}"><span class="idx">${index + 1}</span>
        <div class="body"><div>${kit.code(escape(candidate.text))}</div><div class="meta">${style}${name}</div></div>
        <button type="button" class="tools icon-btn" aria-label="${t('Copy', '复制')}">${I('copy')}</button></div>`;
    }
    if (['failed', 'timeout', 'cancelled'].includes(candidate.status)) {
      const detail = candidate.status === 'cancelled' ? t('Generation stopped.', '生成已停止。')
        : candidate.status === 'timeout' ? t('The model did not reply in time.', '模型未在时限内响应。')
        : t('This candidate could not be generated.', '此候选生成失败。');
      const failure = candidateFailure(kit, candidate, index);
      return `<div class="cand ${candidate.status === 'cancelled' ? '' : 'failed'}"><span class="idx">${index + 1}</span><div class="body" data-model-entry="${index}">
        ${failure || `<div>${detail}</div><div class="meta">${name}</div>`}</div></div>`;
    }
    const streaming = candidate.status === 'streaming';
    const content = streaming ? `<div class="stream">${kit.code(escape(candidate.text))}<span class="tcaret"></span></div>` : skel();
    const status = streaming ? t('Writing…', '生成中…') : candidate.status === 'queued'
      ? t('Queued', '排队中') : t('Waiting for the model', '等待模型响应');
    return slot(index + 1, content, `<span class="t-caption">${status}</span>` + name, 'pending');
  });
  const guard = model.live ? '<span class="guard neutral"></span>' : selected?.guard === 'checking'
    ? `<span class="guard neutral muted-g">${I('shield')}${t('Checking…', '检查中…')}</span>`
    : selected?.guard === 'warn'
      ? `<span class="guard warn">${I('shield')}${t('Review intent · 1', '核对意图 · 1')}</span>`
      : `<span class="guard neutral">${I('shield')}${t('No issues found', '未发现问题')}${I('chevron-down', 's14')}</span>`;
  const stop = generating ? `<button class="btn ghost sm" data-act="stop">${I('close')}${t('Stop', '停止')}</button>` : '';
  let bar = kit.actbar({ canReplace: model.can_replace, copied: model.copied, guard: visibleReady ? guard + stop : stop, edit: visibleReady });
  if (!visibleReady) bar = bar.replace(/<button class="btn (primary|secondary) sm copy"/, '<button disabled class="btn secondary sm copy"');
  const filters = model.candidates.length > 1 ? kit.filterBar(model.styleF, model.detailF, model.candidates.length) : '';
  const empty = `<div class="t-caption">${t('No candidate matches these filters.', '没有符合筛选条件的候选。')}
    <button class="link" data-act="clear-filters">${t('Clear filters', '清除筛选')}</button></div>`;
  return frame(label, generating, `${filters}<div class="cands plate">${rows.length ? rows.join('') : empty}</div>${kit.targetRow(target, false)}`, bar, model.width ?? 456);
}

export function result(kit, model) {
  const { state, original, candidates, can_replace, target, ...options } = model;
  const count = candidates?.length ?? options.count;
  displayCandidates(kit, model);
  const adaptedTarget = target === undefined ? undefined : targetOf(target);
  if (count === 1 && candidates) {
    options.styleF = options.detailF = 'all';
  }
  const live = candidates && ['generating', 'partial', 'cancelled'].includes(state);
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
  if (state === 'generating' && root.querySelector('[data-act="regenerate"]')) {
    root.querySelector('[data-act="regenerate"]').disabled = true;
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
    if (!target?.writeback_reason) markCandidateGesture(candidate, kit, model, args.index);
  }
  if (count === 1 && !target?.writeback_reason) markCandidateGesture(root.querySelector('.rtext'), kit, model, 0);
  for (const [index, value] of ['all', 'Concise', 'Detailed'].entries()) {
    action(root, `.detail-seg button:nth-child(${index + 1})`, 'set_filter', { detail: value });
  }
  if (model.live) bindResult(kit, root, model);
  const head = root.querySelector('.result-head');
  mountCandidateVoice(kit, head, head?.querySelector('[data-act="review"], [data-act="dismiss"]'), model);
  if (model.manual) manualizeResult(kit, root);
  else clarifyNoneTarget(kit, root, adaptedTarget);
  if (target?.writeback_reason) bindClipboardRecovery(kit, root, model, true);
  else addCandidateCopyHint(root.querySelector('.actbar'), kit, model);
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
