import { escape, fragment } from '../surfaces/shared.js';

export function angleLabel(kit, value) {
  return ({
    predictive: kit.t('Complete the thought', '续写意图'),
    casual: kit.t('Conversational', '口语'),
    cautious: kit.t('Cautious', '审慎'),
  })[value] ?? kit.angleT(value);
}

export function iterationLabel(kit, value) {
  const { t } = kit;
  return ({ updating: t('Updating…', '正在更新…'), failed: t('Update failed', '更新失败'),
    cancelled: t('Update stopped', '更新已停止'), unavailable: t('Model unavailable', '模型不可用') })[value] ?? '';
}

export function matchingDraft(kit, card) {
  if (!card.same_as) return '';
  const label = card.same_as === 'original'
    ? kit.t('The model returned the original unchanged.', '模型返回的内容与原文一致。')
    : kit.t('The model returned the same text as the previous version.', '模型返回的内容与上一版一致。');
  return `<div class="t-caption fb-same-draft" role="status" data-same-as="${card.same_as}">${label}</div>`;
}

export function failureText(kit, reason) {
  const { t } = kit;
  return ({
    missing_credential: t('Save an API key for this provider in Settings.', '请在设置中保存该供应商的 API 密钥。'),
    invalid_credential: t('Check the API key format in Settings.', '请在设置中检查 API 密钥格式。'),
    credential_store: t('Check that Windows Credential Manager can read the saved key.', '请检查 Windows 凭据管理器能否读取已保存的密钥。'),
    authentication: t('The provider denied access. Check your key and account permissions.', '供应商拒绝访问，请检查密钥和账户权限。'),
    network: t('Couldn’t connect. Check the network or proxy before retrying.', '无法连接供应商。请检查网络或代理后重试。'),
    timeout: t('The model timed out. Retry when the connection is stable.', '模型响应超时。请在连接稳定后重试。'),
    rate_limit: t('The provider reached its request limit. Wait before retrying.', '供应商返回限流，请稍后再试。'),
    model_unavailable: t('The model or endpoint is unavailable. Check access with the provider.', '模型或请求地址不可用，请核对供应商的访问权限。'),
    endpoint_unavailable: t('Check the saved provider key and connection in Settings.', '请在设置中检查供应商的密钥和连接。'),
    invalid_response: t('The model returned an incomplete or unusable response. Try again when ready.', '模型回复不完整或格式不可用，可手动重试。'),
    truncated: t('Output hit the length limit and was not written to the original text. Shorten the request and retry manually.', '输出因长度上限被截断，未写入原文，可缩短要求后手动重试。'),
    input_budget: t('Shorten the draft and start a new optimization.', '请缩短草稿，再开始一次优化。'),
    output_budget: t('Reduce the requested output and start again.', '请减少输出要求后重新开始。'),
    preferences_changed: t('Settings changed. Review them before generating a new version.', '设置已更改，请核对后重新生成。'),
    cancelled: t('Generation stopped.', '生成已停止。'),
  })[reason] ?? t('Generation failed. Check provider status or try again.', '生成失败。请检查供应商服务状态，或手动重试。');
}

export function candidateFailure(kit, card, index) {
  const { t, I } = kit;
  const { failure } = card;
  if (!failure) return '';
  const args = escape(JSON.stringify({ index, candidate_token: card.candidate_token, attempt: failure.attempt }));
  const action = (name, icon, label) => `<button type="button" class="btn secondary sm" data-act="${name}" data-args="${args}">${I(icon)}${label}</button>`;
  return `<div class="fb-generation-failure" role="status" data-reason="${escape(failure.reason)}">
    <div class="t-caption mono">${t('Candidate', '候选')} ${index + 1} · ${escape(failure.model)}</div>
    ${card.status === 'ready' ? `<div class="t-caption">${t(`Showing retained version v${card.version}.`, `当前显示保留的旧稿 v${card.version}。`)}</div>` : ''}
    <div class="t-caption">${failureText(kit, failure.reason)}</div>
    <div class="po-bar">
      ${failure.can_retry ? action('retry', 'refresh', t('Retry this model', '重试此模型')) : ''}
      ${action('providers', 'providers', t('Provider settings', '供应商设置'))}
    </div></div>`;
}

export function failureMarkup(kit, model) {
  const { t, liveResult: { frame, errBlock } } = kit;
  const rows = model.candidates.map((card, index) => candidateFailure(kit, card, index)).filter(Boolean);
  const fallbackReason = { auth: 'authentication', ratelimit: 'rate_limit', offline: 'network',
    timeout: 'timeout', provider: 'provider' }[model.state];
  const body = rows.length ? `<div class="cands plate fb-failed-slots">${rows.join('')}</div>`
    : errBlock('warning', 'danger', t('Generation failed', '生成失败'), failureText(kit, fallbackReason), '');
  return frame(t('Optimization failed', '优化失败'), false, body, '', model.width ?? 456);
}

// Live controls have already been translated from kit names to bridge intents.
export function clarifyNoneTarget(kit, root) {
  for (const row of root.querySelectorAll('.result .target')) {
    if (!row.querySelector('[data-act="use_selection"]')) continue;
    const label = row.querySelector(':scope > span:not([class])');
    if (label) label.textContent = kit.t('Select text in the original window.', '请先在原窗口选中文字。');
  }
}

// Draft-originated results have no selection target and never replace text in another app.
export function manualizeResult(kit, root) {
  const { t, I } = kit;
  for (const node of root.querySelectorAll('.target, [data-act="use_selection"], [data-act="replace"]')) node.remove();
  const back = `<button type="button" class="btn ghost sm fb-manual-back" data-act="manual_back">${I('pen')}${t('Back to draft', '返回草稿')}</button>`;
  for (const bar of root.querySelectorAll('.actbar')) {
    if (root.querySelector('[data-act="manual_back"]')) break;
    const acts = bar.querySelector('.acts');
    if (acts) acts.prepend(fragment(back));
    else bar.append(fragment(back));
  }
  if (!root.querySelector('[data-act="manual_back"]')) {
    root.querySelector('.result')?.append(fragment(`<div class="actbar fb-manual-foot"><div class="meta"></div><div class="acts">${back}</div></div>`));
  }
  const copy = root.querySelector('.actbar .copy:not(.done):not(.fail)');
  if (copy && !copy.disabled) copy.classList.replace('secondary', 'primary');
}

export function bindResult(kit, root, model) {
  const { t } = kit;
  root.querySelector('.result')?.classList.add('po-live');
  const chosen = root.querySelector('.fsel b');
  if (chosen && model.styleF !== 'all') chosen.textContent = angleLabel(kit, model.styleF);
  const ready = model.candidates.some(c => c.status === 'ready');
  const filtered = model.state === 'ready' && model.candidates.length > 1 && !root.querySelector('[data-cand]');
  if (!ready || filtered) {
    root.querySelector('.result-head [aria-label="Expand"]')?.remove();
    root.querySelectorAll('.actbar .copy, .actbar [aria-label="Edit"]').forEach(el => {
      el.disabled = true;
      el.setAttribute('aria-disabled', 'true');
    });
  }
  const guard = root.querySelector('.guard');
  if (guard) {
    if (!ready || filtered) guard.remove();
    else {
      const label = model.engineering && model.engineering !== 'off'
        ? t('Check industrial constraints', '核对工业约束') : t('Check intent', '检查意图');
      guard.replaceWith(fragment(`<button type="button" class="guard neutral" data-act="review" data-args='{"mode":"guard"}'>
        ${kit.I('shield')}${label}${kit.I('chevron-down', 's14')}</button>`));
    }
  }
  // The passive result has no keyboard focus. Do not claim it handles Ctrl+C or Enter.
  root.querySelectorAll('.actbar [title]').forEach(button => { button.title = button.textContent.trim(); });
  if (ready && !filtered) {
    const button = fragment(`<button class="btn ghost sm po-model" data-act="review" data-args='{"mode":"refine"}'
      title="${t('Change model or detail for the next revision', '调整下次生成的模型与详略')}">${kit.I('models')}${t('Refine', '调整')}</button>`);
    root.querySelector('.result-head .grow')?.after(button);
    for (const label of root.querySelectorAll('[data-cand] .meta .mono')) {
      label.dataset.act = 'review';
      label.dataset.args = JSON.stringify({ mode: 'refine', index: Number(label.closest('[data-cand]').dataset.cand) });
      label.title = t('Choose model and detail', '选择模型与详略');
    }
  }
  root.querySelectorAll('[data-cand] .body .meta .chip').forEach(chip => {
    const entry = model.candidates[Number(chip.closest('[data-cand]').dataset.cand)];
    if (entry) chip.textContent = angleLabel(kit, entry.style);
  });
  for (const [index, candidate] of model.candidates.entries()) {
    const row = root.querySelector(`[data-cand="${index}"]`);
    const text = row?.querySelector('.body > div:first-child') ??
      (model.candidates.length === 1 ? root.querySelector('.rtext') : null);
    if (candidate.status === 'ready' && text) {
      text.textContent = candidate.text;
      text.setAttribute('data-candidate-text', '');
      if (candidate.same_as) text.after(fragment(matchingDraft(kit, candidate)));
    }
    if (!candidate.iteration) continue;
    const message = candidate.iteration === 'updating' ? '' : candidateFailure(kit, candidate, index);
    const status = fragment(message || `<span class="t-caption" role="status">${iterationLabel(kit, candidate.iteration)}</span>`);
    const meta = row?.querySelector('.meta');
    if (meta) meta.append(status);
    else if (model.candidates.length === 1) root.querySelector('.rtext')?.after(status);
  }
}
