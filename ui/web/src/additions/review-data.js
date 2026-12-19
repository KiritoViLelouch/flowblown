import { action, escape, fragment, targetOf } from '../surfaces/shared.js';
import { mountCandidateVoice } from './candidate-voice.js';
import { checkLabel } from './prompt-tools.js';
import { batchRegenerate, bindClipboardRecovery, candidateFailure, generationArgs, iterationLabel, matchingDraft } from './result-data.js';
import { addCandidateCopyHint, markCandidateGesture } from './candidate-gesture.js';

// Draft-originated reviews keep copy/edit/refine/compare; no selection target or replace.
export function manualizeReview(kit, win) {
  const { t, I } = kit;
  if (!win) return;
  for (const node of win.querySelectorAll('.target, [data-act="replace"], [data-act="use_selection"], [data-act="use-selection"]')) node.remove();
  const foot = win.querySelector('.rwin-foot');
  if (!foot) return;
  if (!foot.querySelector('[data-act="manual_back"]')) {
    const back = `<button type="button" class="btn ghost sm fb-manual-back" data-act="manual_back">${I('pen')}${t('Back to draft', '返回草稿')}</button>`;
    const anchor = foot.querySelector('.grow') ?? foot.querySelector('[data-act="edit"]') ?? foot.querySelector('.acts');
    if (anchor) anchor.insertAdjacentHTML('afterend', back);
    else foot.append(fragment(back));
  }
  if (!foot.querySelector('[data-act="back_compact"]')) {
    const hint = [...foot.querySelectorAll('.t-caption')].find(node => /replace|替换/i.test(node.textContent));
    hint?.remove();
  }
  const copy = foot.querySelector('.copy');
  if (copy && !copy.disabled && !copy.classList.contains('done') && !copy.classList.contains('fail')) {
    copy.classList.replace('secondary', 'primary');
  }
}

// Keep the kit's frame, rail, segmented controls and target footer. The design examples
// inside the panels cannot describe a live session.
export function liveReview(kit, model) {
  const { t, I } = kit;
  const { mode, sel: index = 0, candidates, editing, updating, issues = [] } = model;
  const card = candidates[index];
  const engineering = model.engineering && model.engineering !== 'off';
  const checked = mode === 'guard' && (model.guard_checked ?? model.issues !== undefined);
  const root = fragment(kit.review(mode, { target: targetOf(model.target), marks: false }));
  const win = root.querySelector('.rwin');
  win.classList.add('po-live');
  win.querySelectorAll('.rwin-head .chip').forEach(node => node.remove());
  const title = t(`Candidate ${index + 1}`, `候选 ${index + 1}`);
  const version = card.version ? `v${card.version} / ${card.versions}` : '';
  const pause = updating || editing ? ' disabled' : '';
  const choices = model.available_models ?? [];
  const versionModel = choices.find(choice => choice.id === card.model)?.title ?? card.model;
  const sharedVersion = mode === 'refine' && !editing && card.next_model === card.model;
  const bar = `<div class="main-bar"><span class="t-subtitle">${title}</span>
    ${sharedVersion ? '' : `<span class="t-caption mono">${t('This version', '本版')} · ${escape(versionModel)}</span>`}<span class="grow"></span>
    <button class="icon-btn" data-act="version" data-args='{"index":${index},"change":-1}' aria-label="${t('Earlier version','上一版本')}"${card.version > 1 ? pause : ' disabled'}>‹</button>
    <span class="t-caption">${version}</span>
    <button class="icon-btn" data-act="version" data-args='{"index":${index},"change":1}' aria-label="${t('Later version','下一版本')}"${card.version < card.versions ? pause : ' disabled'}>›</button></div>`;
  const pane = (heading, orig = false) => `<div class="pane${orig ? ' orig' : ''}">
    <div class="pane-head">${heading}</div><div class="pane-body" ${orig ? 'data-original-text' : 'data-candidate-text'}></div></div>`;
  const main = win.querySelector('.main');
  const side = win.querySelector('.rside');
  const status = updating ? iterationLabel(kit, 'updating') : card.iteration === 'cancelled'
    ? t('Update stopped. The previous version is still selected.', '更新已停止，已保留上一个版本。') : model.iteration_error
    ? t('Generation failed. The previous version is still selected.', '生成失败，已保留上一个版本。') : '';
  const options = choices.map(entry =>
    `<option value="${escape(entry.id)}" ${entry.id === card.next_model ? 'selected' : ''}>${escape(entry.title)}</option>`).join('');
  const nextArgs = escape(JSON.stringify(generationArgs(card, index)));
  const modelLabel = sharedVersion ? t('This version and single generations in this window', '本版及本窗口单条生成用的模型')
    : t('Model for single generations in this window', '本窗口单条生成用的模型');
  const inputs = !options ? '' : `<div class="po-bar po-options">
    <label>${modelLabel}<select name="model" class="field" data-next-model-choice
      data-args="${nextArgs}"${pause}>
      <option value=""${card.next_model ? '' : ' selected'}>${t('Follow each version’s model', '跟随各条的版本模型')}</option>
      ${options}</select></label>
    <label>${t('Detail', '详略')}<select name="depth" class="field"${pause}>
    <option value="quick">${kit.vT('Concise')}</option>
    <option value="deep" ${card.detail === 'Detailed' ? 'selected' : ''}>${kit.vT('Detailed')}</option></select></label></div>`;
  const refineArgs = escape(JSON.stringify({ ...generationArgs(card, index), attempt: card.failure?.attempt }));
  const directions = [
    ['polish', t('Polish', '润色')],
    ['formal', t('Formalize', '正式化')],
    ['casual', t('Casual', '口语化')],
    ['shorten', t('Shorten', '缩短')],
    ['elaborate', t('Elaborate', '展开')],
    ['rephrase', t('Rephrase', '重述')],
    ['translate', t('Translate to English', '翻译成英文')],
  ];
  const feedback = `<div data-form class="po-label">${inputs}
    <div class="po-label fb-feedback-entry"><label class="po-label">${t('What should change?', '哪里需要调整？')}
      <textarea id="feedback" name="feedback" class="field" rows="3" maxlength="4000"
        placeholder="${t('Leave blank to regenerate', '留空可重新生成')}"${pause}></textarea></label>
      <div class="fb-direction-chips" role="group" aria-label="${t('Quick directions', '快捷方向')}">
        ${directions.map(([id, label]) => `<button type="button" class="btn ghost sm fb-direction-chip" data-direction="${id}"${pause}>${label}</button>`).join('')}
      </div>
      <div class="po-bar fb-refine-actions"><button class="btn primary sm" data-act="refine" data-args="${refineArgs}"
        data-fields${card.generation_token ? pause : ' disabled'}>${I('sparkle-solo')}${t('Refine', '调整')}</button></div>
    </div></div>`;
  main.classList.add('po-data');
  main.replaceChildren(fragment(bar));
  if (model.can_favorite && !editing && !updating) {
    const star = fragment(`<button class="btn ghost sm" data-act="template_from_review"
      data-args='{"index":${index},"version":${card.version}}'>${t('Save as template','另存为模板')}</button>`);
    main.querySelector('.main-bar .grow')?.before(star);
  }
  if (status) main.append(fragment(`<span class="t-caption" role="status">${status}</span>`));
  if (model.audit) {
    const audit = model.audit;
    const auditText = [
      t('Provider', '供应商') + ': ' + audit.provider,
      t('Model', '模型') + ': ' + audit.model,
      t('Requests', '请求次数') + ': ' + audit.request_count,
      t('Professional mode', '专业模式') + ': ' + audit.professional_mode,
      t('Memory/profile', '记忆/档案') + ': ' + (audit.memory_included || audit.profile_included ? t('Included', '已包含') : t('None', '未包含')),
      audit.failure ? t('Failure', '失败') + ': ' + audit.failure : '',
    ].filter(Boolean).join(' · ');
    main.append(fragment(`<div class="fb-audit-card" data-audit-card><span class="t-caption">${escape(auditText)}</span><button type="button" class="btn ghost sm" data-audit-export>${t('Export redacted audit','导出脱敏审计')}</button></div>`));
  }
  if (card.same_as && !editing) main.append(fragment(matchingDraft(kit, card)));
  if (card.failure && !editing && !updating) main.append(fragment(candidateFailure(kit, card, index)));
  if (mode === 'compare') {
    main.append(fragment(`<div class="cmp">${pane(t('Original', '原文'), true)}${pane(title)}</div>`));
    if (model.can_favorite && model.comparison_options && model.original.length <= 8000 && !editing && !updating) {
      const coordinates = model.comparison_options;
      const controls = fragment(`<div class="po-bar fb-review-check">
        <span class="t-caption">${t('A · current version','A · 当前版本')}</span>
        ${coordinates.length ? `<select class="field" aria-label="${t('Optional version B','可选的 B 版本')}">
          <option value="">${t('B · none','B · 暂不选择')}</option>
          ${coordinates.map(({index:n,version:v},i) => `<option value="${i}">B · ${t('Candidate','候选')} ${n+1} · v${v}</option>`).join('')}
        </select>` : ''}
        <button class="btn secondary sm" data-act="compare_from_review">${t('Open local check','带入本地核对')}</button>
        <span class="t-caption">${t('Opens in Prompt Profiles. No send or save.', '在提示档案中打开，不发送、不保存。')}</span>
      </div>`);
      const button = controls.querySelector('button');
      const select = controls.querySelector('select');
      const bind = () => {
        const other = select?.value ? coordinates[Number(select.value)] : null;
        button.dataset.args = JSON.stringify({index,version:card.version,other});
      };
      bind();
      select?.addEventListener('change', bind);
      main.append(controls);
    }
  } else if (mode === 'refine') {
    if (editing) {
      main.append(fragment(`<label class="po-label">${t('Edit this version', '编辑当前版本')}
        <textarea id="revision" class="field" rows="10">${escape(card.text)}</textarea></label>
        <div class="po-bar"><button class="btn primary sm" data-act="commit_edit" data-args='{"index":${index}}'
          data-args-from="#revision" data-args-key="text">${t('Save new version', '另存为新版本')}</button>
        <button class="btn ghost sm" data-act="review" data-args='{"mode":"refine"}'>${t('Cancel','取消')}</button></div>`));
    } else {
      main.append(fragment(pane(title) + feedback));
      const refine = main.querySelector('.fb-refine-actions [data-act="refine"]');
      mountCandidateVoice(kit, refine?.closest('[data-form]'), refine, model, true);
    }
    side.replaceChildren(fragment(`<div class="t-overline">${t('Source', '来源')}</div>${pane(t('Original', '原文'), true)}`));
  } else {
    main.append(fragment(pane(title)));
    side.replaceChildren(fragment(`<div class="t-subtitle">${t('Intent Guard', '意图守护')}</div>`));
    if (checked) {
      const status = issues.length ? t(`${model.findings ?? issues.length} differences to review`, `${model.findings ?? issues.length} 项差异待核对`)
        : t('No issues found by the local check.', '本地规则未发现问题。');
      side.append(fragment(`<div class="t-caption" data-guard-status="checked" role="status">${status}</div>`));
      for (const item of issues) side.append(fragment(`<div class="chk"><span class="st warn">${I('warning')}</span>
        <div><div class="ct">${escape(checkLabel(item.kind,t))}</div><div class="cd">${escape(item.message)}</div></div></div>`));
      if (model.findings > issues.length) side.append(fragment(`<div class="t-caption">${t('First 32 flags shown.','仅显示前 32 条。')}</div>`));
      if (engineering) {
        side.append(fragment(`<div class="t-caption">${t('Industrial review · Verify scope and assumptions against the original.', '工业核对 · 请对照原文确认范围和假设。')}</div>`));
        for (const line of model.constraints ?? []) side.append(fragment(`<div class="fb-source">${escape(line)}</div>`));
      }
    } else {
      side.append(fragment(`<div class="t-caption" data-guard-status="unchecked">${t('This version has not been checked.', '当前版本尚未检查。')}</div>`));
    }
    side.append(fragment(pane(t('Original', '原文'), true)));
  }
  const checkLabelText = engineering ? t('Check industrial constraints', '核对工业约束') : t('Check intent', '检查意图');
  win.querySelector('.rwin-foot .guard').replaceWith(fragment(`<button type="button" class="guard neutral">${I('shield')}${checkLabelText}</button>`));
  for (const body of win.querySelectorAll('[data-original-text]')) body.textContent = model.original;
  for (const body of win.querySelectorAll('[data-candidate-text]')) body.textContent = card.text;
  for (const [i, tile] of win.querySelectorAll('.rc:not(.orig)').entries()) {
    const entry = candidates[i];
    tile.classList.toggle('on', i === index);
    const label = entry.iteration ? iterationLabel(kit, entry.iteration) : kit.vT(entry.detail);
    const tags = kit.chip(label, ['failed', 'unavailable'].includes(entry.iteration) ? 'warning' : 'neutral');
    tile.querySelector('.tags').replaceChildren(fragment(tags));
    if (entry.status === 'ready' && !editing) {
      tile.querySelector('.txt').textContent = entry.text;
      tile.dataset.act = 'select_candidate';
      tile.dataset.args = JSON.stringify({ index: i });
      if (!model.target?.writeback_reason) markCandidateGesture(tile, kit, model, i);
    } else if (entry.status !== 'ready') {
      tile.querySelector('.txt').textContent = ['failed', 'timeout'].includes(entry.status) ? t('Failed', '失败')
        : entry.status === 'cancelled' ? t('Stopped', '已停止')
        : entry.status === 'queued' ? t('Queued', '排队中') : t('Waiting…', '等待中…');
      if (entry.failure && !editing) tile.append(fragment(candidateFailure(kit, entry, i)));
    }
  }
  action(win, '.winctl .close', 'dismiss');
  action(win, '.rail > button', 'regenerate');
  batchRegenerate(kit, win.querySelector('[data-act="regenerate"]'), model);
  action(win, '.rwin-foot .copy', 'copy');
  action(win, '.rwin-foot .btn.ghost', 'edit');
  const generating = candidates.some(({ status, iteration }) =>
    ['queued', 'waiting', 'streaming'].includes(status) || iteration === 'updating');
  if (generating) {
    win.querySelector('.rwin-foot .grow')?.after(fragment(
      `<button type="button" class="btn ghost sm" data-act="stop">${I('close')}${t('Stop', '停止')}</button>`));
  }
  action(win, '[data-act="to-compact"]', 'back_compact');
  action(win, '.guard', 'review', { mode: 'guard' });
  for (const [i, tab] of ['compare', 'refine', 'guard'].entries()) {
    action(win, `.rwin-head .seg button:nth-child(${i + 1})`, 'review', { mode: tab });
  }
  if (!win.querySelector('[data-act="back_compact"]')) {
    win.querySelector('.rwin-foot .t-caption')?.replaceWith(fragment(
      `<button class="btn ghost sm" data-act="back_compact">${t('Back to compact', '返回精简')} · Esc</button>`));
  }
  if (model.copied || model.copy_failed) win.querySelector('.copy').textContent = model.copied ? t('Copied', '已复制') : t('Retry copy', '重试复制');
  if (!model.can_replace || editing) win.querySelector('[data-act="replace"]').disabled = true;
  if (editing) win.querySelector('.copy').disabled = true;
  if (pause) win.querySelector('[data-act="edit"]').disabled = true;
  if (editing || generating) {
    win.querySelector('[data-act="regenerate"]').disabled = true;
  }
  if (model.manual) manualizeReview(kit, win);
  if (model.target?.writeback_reason) bindClipboardRecovery(kit, win, model);
  else if (!editing) addCandidateCopyHint(win.querySelector('.rwin-foot'), kit, model);
  return root;
}
