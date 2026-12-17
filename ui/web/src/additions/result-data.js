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
    network: t('Couldn’t reach the provider. You can retry manually.', '无法连接供应商，可手动重试。'),
    connection_failed: t('Couldn’t establish a connection to the provider. You can retry manually.', '未能建立与供应商的连接，可手动重试。'),
    connection_interrupted: t('The request connection ended before the response was complete. You can retry manually.', '回复完整返回前请求连接已中断，可手动重试。'),
    transport_error: t('The request encountered a transport error. You can retry manually.', '请求传输发生错误，可手动重试。'),
    timeout: t('The response did not arrive within the time limit. You can retry manually.', '回复未在时限内返回，可手动重试。'),
    rate_limit: t('The provider reached its request limit. Wait before retrying.', '供应商返回限流，请稍后再试。'),
    quota_exhausted: t('The provider reported insufficient usage quota or balance. Check your account before retrying.', '供应商报告用量额度或余额不足，请检查账户后再试。'),
    model_unavailable: t('The model or endpoint is unavailable. Check access with the provider.', '模型或请求地址不可用，请核对供应商的访问权限。'),
    endpoint_unavailable: t('Check the saved provider key and connection in Settings.', '请在设置中检查供应商的密钥和连接。'),
    request_parameters: t('The provider rejected the request parameters. Check the selected model or simplify the request before retrying.', '供应商拒绝了请求参数。请检查所选模型，或简化要求后手动重试。'),
    provider_service: t('The provider returned a server error. Check its service status before retrying.', '供应商返回了服务端错误。请查看服务状态后手动重试。'),
    local_processing: t('FlowBlown couldn’t complete local processing. Your text is still available. Retry manually or check the local log.', 'FlowBlown 未能完成本地处理。原有文字仍可使用，可手动重试或查看本地日志。'),
    invalid_response: t('The model returned an incomplete or unusable response. Try again when ready.', '模型回复不完整或格式不可用，可手动重试。'),
    continuation_perspective: t('The continuation changed the writer’s perspective. Your draft is still available. Clarify the direction and retry manually.', '续写接错了作者视角，原稿已保留。可在原稿中写明续写方向后手动重试。'),
    truncated: t('Output hit the length limit and was not written to the original text. Shorten the request and retry manually.', '输出因长度上限被截断，未写入原文，可缩短要求后手动重试。'),
    input_budget: t('Shorten the draft and start a new optimization.', '请缩短草稿，再开始一次优化。'),
    output_budget: t('Reduce the requested output and start again.', '请减少输出要求后重新开始。'),
    preferences_changed: t('Settings changed. Review them before generating a new version.', '设置已更改，请核对后重新生成。'),
    cancelled: t('Generation stopped.', '生成已停止。'),
  })[reason] ?? t('Generation failed without a specific cause. Check the provider’s status or retry manually.', '生成失败，未返回可用的具体原因。请检查供应商服务状态，或手动重试。');
}

export function candidateFailure(kit, card, index) {
  const { t, I } = kit;
  const { failure } = card;
  if (!failure) return '';
  const args = escape(JSON.stringify({ index, candidate_token: card.candidate_token, attempt: failure.attempt }));
  const action = (name, icon, label) => `<button type="button" class="btn secondary sm" data-act="${name}" data-args="${args}">${I(icon)}${label}</button>`;
  const hasProviderAction = !['cancelled', 'preferences_changed'].includes(failure.reason);
  return `<div class="fb-generation-failure" role="status" data-reason="${escape(failure.reason)}">
    <div class="t-caption mono">${t('Candidate', '候选')} ${index + 1} · ${escape(failure.model)}</div>
    ${card.status === 'ready' ? `<div class="t-caption">${t(`Showing retained version v${card.version}.`, `当前显示保留的旧稿 v${card.version}。`)}</div>` : ''}
    <div class="t-caption">${failureText(kit, failure.reason)}</div>
    ${failure.can_retry || hasProviderAction ? `<div class="po-bar">
      ${failure.can_retry ? action('retry', 'refresh', t('Retry this model', '重试此模型')) : ''}
      ${hasProviderAction ? action('providers', 'providers', t('Provider settings', '供应商设置')) : ''}
    </div>` : ''}</div>`;
}

export function failureMarkup(kit, model) {
  const { t, liveResult: { frame, errBlock } } = kit;
  const rows = model.candidates.flatMap((card, index) => {
    const failure = candidateFailure(kit, card, index);
    return failure ? [`<div data-model-entry="${index}">${failure}</div>`] : [];
  });
  const fallbackReason = { auth: 'authentication', ratelimit: 'rate_limit', offline: 'network',
    timeout: 'timeout', provider: 'provider' }[model.state];
  const body = rows.length ? `<div class="cands plate fb-failed-slots">${rows.join('')}</div>`
    : errBlock('warning', 'danger', t('Generation failed', '生成失败'), failureText(kit, fallbackReason), '');
  return frame(t('Optimization failed', '优化失败'), false, body, '', model.width ?? 456);
}

export function generationArgs(card, index) {
  return { index, candidate_token: card.candidate_token, generation_token: card.generation_token };
}

export function clipboardReason(kit, reason) {
  const { t } = kit;
  return ({
    clipboard_busy: t('The clipboard is busy.', '剪贴板正被占用。'),
    clipboard_changed: t('The clipboard changed during the write.', '写入期间剪贴板内容发生变化。'),
    clipboard_unsupported: t('The existing clipboard contents couldn’t be preserved.', '无法安全保留剪贴板中的现有内容。'),
  })[reason] ?? '';
}

export function clipboardRetryAdvice(kit, reason) {
  const { t } = kit;
  return reason === 'clipboard_unsupported'
    ? t('If you no longer need the clipboard contents, copy plain text from Notepad first.',
      '确认不再需要当前剪贴板内容后，可先从记事本复制纯文本。')
    : reason === 'clipboard_busy'
      ? t('Wait for the clipboard to become available.', '请稍等剪贴板空闲。')
      : '';
}

export function bindClipboardRecovery(kit, root, model, compact = false) {
  const { t } = kit;
  const reason = model.target?.writeback_reason;
  const message = clipboardReason(kit, reason);
  const row = root.querySelector('.target');
  if (!message || !row) return;
  const canRetry = model.can_replace && model.target.retry_replace;
  const retry = reason === 'clipboard_busy'
    ? t('Wait, then retry with the same selection.', '稍候回到原选区重试。')
    : t('Return to the original selection and retry.', '回到原选区后重试。');
  const recovery = reason === 'clipboard_unsupported'
    ? t('Save its contents before copying the candidate.', '复制候选前，请先保存剪贴板内容。')
    : canRetry ? retry : t('Check the editor before pasting manually.', '手动粘贴前，请先检查编辑器。');
  const label = row.querySelector(':scope > span:not([class])');
  if (label) {
    label.textContent = `${message} ${recovery}`;
    label.setAttribute('role', 'status');
    label.dataset.writebackReason = reason;
  }
  row.classList.add('warn');
  if (compact) {
    let recheck = row.querySelector('[data-act="use_selection"]');
    if (!recheck) {
      recheck = document.createElement('button');
      recheck.className = 'btn ghost sm';
      recheck.type = 'button';
      recheck.dataset.act = 'use_selection';
      row.append(recheck);
    }
    recheck.textContent = t('Recheck selection', '重新核对选区');
  }
  if (canRetry) {
    const index = model.sel ?? 0;
    const button = root.querySelector('[data-act="replace"]');
    if (button && !button.disabled) {
      button.textContent = t('Retry replacement', '重试替换');
      button.title = button.textContent;
      button.dataset.args = JSON.stringify(generationArgs(model.candidates[index], index));
    }
  }
}

export function batchRegenerate(kit, button, model, compact = false) {
  if (!button) return;
  if (!model.batch_token) {
    button.disabled = true;
    return;
  }
  const full = kit.t('Regenerate all with each version’s model', '按各条版本模型重写全部');
  button.dataset.args = JSON.stringify({ batch_token: model.batch_token });
  button.classList.add('fb-batch-regenerate');
  if (compact) {
    button.classList.replace('icon-btn', 'btn');
    button.classList.add('ghost', 'sm');
  }
  button.title = full;
  button.setAttribute('aria-label', full);
  button.replaceChildren(fragment(`${kit.I('refresh', 's14')}<span>${compact ? kit.t('Regenerate all with original models', '按原模型重写全部') : full}</span>`));
}

export function toggleModelMenu(result, index = '') {
  for (const menu of result.querySelectorAll('[data-next-model-menu]')) {
    menu.hidden = menu.dataset.nextModelMenu !== index;
  }
  for (const button of result.querySelectorAll('[data-model-menu-toggle]')) {
    button.setAttribute('aria-expanded', String(button.dataset.modelMenuToggle === index));
  }
}

function addModelControls(kit, result, card, index, choices, container) {
  const { t, I } = kit;
  const name = id => choices.find(choice => choice.id === id)?.title ?? id;
  const generated = card.status === 'ready';
  const updating = card.iteration === 'updating';
  const effective = card.next_model ?? card.model;
  const sameModel = generated && card.next_model === card.model;
  const current = generated && card.next_model && !sameModel
    ? `<span class="t-caption mono">${t('This version', '本版')} · ${escape(name(card.model))}</span>` : '';
  let label = t('Next', '下次');
  if (sameModel) label = t('This version and next', '本版和下次');
  else if (generated && !card.next_model) label = t('This version', '本版');
  const args = generationArgs(card, index);
  const disabled = updating ? ' disabled' : '';
  container.append(fragment(`<div class="fb-candidate-controls">${current}
    <button type="button" class="btn ghost sm mono fb-next-model" data-model-menu-toggle="${index}"
      aria-controls="fb-next-model-${index}" aria-expanded="false"
      title="${t('Choose a model for single generations in this window', '选择本窗口单条生成用的模型')}"${disabled}>
      <span>${label} · ${escape(name(effective))}</span>${I('chevron-down', 's14')}</button>
    <button type="button" class="btn ghost sm" data-act="regenerate_candidate"
      data-args="${escape(JSON.stringify(args))}"${disabled}>
      ${I('refresh', 's14')}${t('Regenerate this', '重写此条')}</button></div>`));
  if (updating) return;

  const option = (model, title) => {
    const selected = model === (card.next_model ?? null);
    return `<button type="button" class="btn ghost sm" data-act="set_next_model"
      aria-pressed="${selected}" data-args="${escape(JSON.stringify({ ...args, model }))}">
      <span>${escape(title)}</span>${selected ? I('check', 's14') : ''}</button>`;
  };
  const title = t('Model for single generations in this window', '本窗口 · 下次单条生成');
  const menu = fragment(`<section class="fb-next-model-menu" id="fb-next-model-${index}" data-next-model-menu="${index}"
    data-generation-token="${card.generation_token}" aria-labelledby="fb-next-model-title-${index}" hidden>
    <div class="fb-next-model-head"><b id="fb-next-model-title-${index}">${title}</b>
      <button type="button" class="icon-btn" data-model-menu-close aria-label="${t('Close model choices', '关闭模型列表')}">${I('close', 's14')}</button></div>
    <div class="fb-next-model-list">
      ${option(null, t('Follow each version’s model', '跟随各条的版本模型'))}
      ${choices.map(choice => option(choice.id, choice.title)).join('')}</div></section>`);
  const anchor = result.querySelector('.original') ?? result.querySelector('.result-head');
  anchor?.after(menu);
}

// Live controls have already been translated from kit names to bridge intents.
export function clarifyNoneTarget(kit, root, adaptedTarget) {
  for (const row of root.querySelectorAll('.result .target')) {
    const action = row.querySelector('[data-act="use_selection"]');
    if (!action) continue;
    const label = row.querySelector(':scope > span:not([class])');
    if (adaptedTarget === 'none') {
      if (label) label.textContent = kit.t('Select text in the original window.', '请先在原窗口选中文字。');
    } else if (adaptedTarget && !adaptedTarget.fresh && adaptedTarget.fail) {
      if (label) label.textContent = kit.t('Could not verify the field selection; copying is still available.', '无法核实字段选区，仍可复制。');
      action.textContent = kit.t('Recheck selection', '重新核对选区');
    }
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
  const result = root.querySelector('.result');
  result?.classList.add('po-live');
  batchRegenerate(kit, root.querySelector('[data-act="regenerate"]'), model, true);
  const chosen = root.querySelector('.fsel b');
  if (chosen && model.styleF !== 'all') chosen.textContent = angleLabel(kit, model.styleF);
  const ready = model.candidates.some(c => c.status === 'ready');
  const filtered = ready && model.candidates.length > 1 && !root.querySelector('[data-cand]');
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
      title="${t('Give feedback or change the model and detail for single generations', '反馈要求，或调整单条生成的模型和详略')}">${kit.I('models')}${t('Refine', '调整')}</button>`);
    root.querySelector('.result-head .grow')?.after(button);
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
    if (candidate.generation_token && model.available_models?.length) {
      const meta = row?.querySelector('.meta');
      const failed = root.querySelector(`[data-model-entry="${index}"]`);
      const container = meta ?? failed;
      if (container) {
        meta?.querySelector('.mono')?.remove();
        addModelControls(kit, result, candidate, index, model.available_models, container);
      } else if (candidate.status === 'ready' && model.candidates.length === 1 && text) {
        const single = document.createElement('div');
        single.className = 'fb-single-model';
        text.after(single);
        addModelControls(kit, result, candidate, index, model.available_models, single);
      }
    }
    if (!candidate.iteration) continue;
    const message = candidate.iteration === 'updating' ? '' : candidateFailure(kit, candidate, index);
    const status = fragment(message || `<span class="t-caption" role="status">${iterationLabel(kit, candidate.iteration)}</span>`);
    const meta = row?.querySelector('.meta');
    if (meta) meta.append(status);
    else if (model.candidates.length === 1) root.querySelector('.rtext')?.after(status);
  }
  result?.addEventListener('click', event => {
    const toggle = event.target.closest('[data-model-menu-toggle]');
    const open = toggle?.getAttribute('aria-expanded') === 'true';
    if (toggle && !toggle.disabled) {
      toggleModelMenu(result, open ? undefined : toggle.dataset.modelMenuToggle);
      event.stopPropagation();
    } else if (event.target.closest('[data-model-menu-close]')) {
      toggleModelMenu(result);
      event.stopPropagation();
    } else if (!event.target.closest('[data-next-model-menu]')) {
      toggleModelMenu(result);
    }
  });
}
