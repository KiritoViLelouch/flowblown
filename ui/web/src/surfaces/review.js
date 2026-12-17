import { liveReview, manualizeReview } from '../additions/review-data.js';
import { clipboardReason, clipboardRetryAdvice, failureText } from '../additions/result-data.js';
import { action, displayCandidates, escape, fragment, targetOf } from './shared.js';

function continuationReview(kit, model) {
  const { t, I } = kit;
  const { phase, version, prefix, suffix, from_editor, can_append, editor_limits_known, detached, status, route, memory, failure, writeback_reason } = model;
  const input = phase === 'input';
  const ready = phase === 'ready';
  const titles = {
    busy: t('The previous request is still stopping.', '上一条请求仍在停止。'),
    selection_changed: suffix
      ? t('The original input field or selection changed. You can copy the continuation.', '原输入框或选区已变化，可以手动复制续写。')
      : t('The original input field or selection changed. Close this window and reopen Continue in the editor.', '原输入框或选区已变化。请关闭此窗口，在原编辑器里重新打开续写。'),
    preferences_changed: t('The model or preferences changed. Review the settings and generate again.', '模型或偏好已更改。请核对后重新生成。'),
    input_budget: t('Shorten the draft before generating.', '请缩短草稿后再生成。'),
    invalid_response: t('The model didn’t return a usable continuation.', '模型未返回可用的续写。'),
    failed: t('Couldn’t generate the continuation.', '续写生成失败。'),
    auth: t('Check the provider’s credentials in Settings.', '请在设置中检查供应商凭据。'),
    timeout: t('The model didn’t respond in time.', '模型响应超时。'),
    ratelimit: t('The provider reached its request limit.', '已达到供应商的请求限制。'),
    offline: t('Couldn’t connect to the provider.', '无法连接模型供应商。'),
    copied: t('Copied.', '已复制。'),
    copy_failed: t('Couldn’t copy. The continuation is still available.', '复制失败，续写内容仍可用。'),
    append_unconfirmed: t('Couldn’t verify the append. Check the text in your editor.', '无法确认追加结果，请检查编辑器中的文本。'),
    append_blocked: t('Couldn’t append in place. Check the length limit or copy the continuation.', '无法在原处追加，请检查长度限制或手动复制续写。'),
  };
  const preference = {
    general: t('General continuation', '通用续写'),
    available: t('Uses confirmed preferences only when they match', '仅在匹配时使用已确认偏好'),
    confirmed: t('Using confirmed preferences', '使用已确认偏好'),
  }[memory];
  const button = (name, title, style = 'secondary', attrs = '') =>
    `<button class="btn ${style} sm" type="button" data-act="continuation_action"
      data-args="${escape(JSON.stringify({action: name, version}))}" ${attrs}>${title}</button>`;
  const generate = button('send', failure ? t('Retry continuation', '重试续写') : t('Generate continuation', '生成续写'),
    'primary', 'data-fields');
  const providerSettings = failure ? button('providers', t('Provider settings', '供应商设置'),
    'secondary', 'data-fields data-fields-unvalidated') : '';
  const instructions = from_editor && !can_append && !detached
    ? t('You can copy the result to your editor.', '可以复制结果，再粘贴回编辑器。')
    : '';
  const editorLimits = ready && can_append && !editor_limits_known
    ? t('For field-specific validation, copy and paste the continuation.', '如需遵循输入框自身的校验规则，请复制后手动粘贴。')
    : '';
  const disclosure = `<span class="t-caption" data-continuation-disclosure>${memory === 'general'
    ? t('Generate sends the draft to the model shown here.', '点击生成后，草稿会发送给所示模型。')
    : t('Generate sends the draft and any matching confirmed preferences to the model shown here.',
      '点击生成后，草稿和匹配的已确认偏好会发送给所示模型。')}</span>`;
  const progress = phase === 'generating' ? t('Generating…', '正在生成…')
    : phase === 'transferring' ? t('Working…', '正在处理…') : '';
  const retryAppend = ready && status === 'clipboard_refused' && can_append;
  const clipboardStatus = ready && writeback_reason
    ? [clipboardReason(kit, writeback_reason), retryAppend && clipboardRetryAdvice(kit, writeback_reason),
      retryAppend ? t('Retry append or copy the continuation.', '可重试追加或复制续写。')
        : t('Check the editor before pasting the continuation.', '手动粘贴续写前，请先检查原编辑器。')].filter(Boolean).join(' ')
    : '';
  const root = fragment(`<section class="rwin po-live fb-continuation" aria-labelledby="continuation-title">
    <header class="rwin-head"><span class="brand" aria-hidden="true">${I('sparkle-solo')}</span>
      <span class="ttl" id="continuation-title">${t('Continue in my style', '按我的习惯接着写')}</span><span class="grow"></span>
      <div class="winctl"><button type="button" class="close" data-act="dismiss" aria-label="${t('Close', '关闭')}">${I('win-close')}</button></div>
    </header>
    <div class="fb-continuation-layout po-data" data-form>
      <div class="fb-continuation-route">
        <strong>${escape(route)}</strong><span class="t-caption">${preference}</span>${disclosure}
      </div>
      <div class="fb-continuation-body">
        ${!input ? `<div class="pane orig"><div class="pane-head">${t('Draft', '草稿')}</div>
          <div class="pane-body" data-continuation-prefix></div></div>`
          : `<label class="po-label" for="continuation-prefix">${t('Draft to continue', '待续写的草稿')}
          <textarea class="field" id="continuation-prefix" name="prefix" rows="3" maxlength="12000" required ${detached ? 'readonly' : ''}
            placeholder="${t('Enter the beginning of your draft', '输入要接着写的开头')}"></textarea></label>`}
        ${suffix ? `<div class="pane"><div class="pane-head">${t('Continuation only', '仅续写内容')}</div>
          <div class="pane-body" data-continuation-suffix></div></div>` : ''}
      </div>
      <div class="rwin-foot">
        <p class="t-caption fb-continuation-status" role="status" data-reason="${escape(writeback_reason ?? failure ?? '')}">${failure && status !== 'selection_changed' ? failureText(kit, failure) :
            clipboardStatus || titles[status] || progress || editorLimits || (input || (ready && !can_append) ? instructions : '')}</p>
        <div class="po-bar">
          ${input && !detached ? generate : ''}
          ${input ? providerSettings : ''}
          ${ready && can_append ? button('append', retryAppend ? t('Retry append', '重试追加') : t('Confirm and append', '确认追加'), 'primary') : ''}
          ${ready ? button('copy_suffix', t('Copy continuation', '复制续写')) : ''}
          ${ready ? button('copy_draft', t('Copy full draft', '复制完整草稿')) : ''}
          <button class="btn ghost sm" type="button" data-act="dismiss">${failure ? t('Close', '关闭') : t('Cancel', '取消')}</button>
        </div>
      </div>
    </div>
  </section>`);
  const source = root.querySelector('[data-continuation-prefix]');
  const preview = root.querySelector('[data-continuation-suffix]');
  const field = root.querySelector('#continuation-prefix');
  if (source) source.textContent = prefix;
  if (preview) preview.textContent = suffix;
  if (field) field.value = prefix;
  return root;
}

export function review(kit, model) {
  if (model.continuation) return continuationReview(kit, model.continuation);
  displayCandidates(kit, model);
  if (model.editing !== undefined) return liveReview(kit, model);
  const target = model.target === undefined ? undefined : targetOf(model.target);
  const root = fragment(model.footer_only
    ? `<div class="rwin" style="display:block; width:980px">${kit.reviewFoot(target, false)}</div>`
    : kit.review(model.mode, { target, marks: false }));
  if (model.candidates) {
    const candidate = model.candidates[model.sel ?? 0];
    const body = root.querySelector('.pane:not(.orig) .pane-body');
    if (body) body.textContent = candidate?.text ?? '';
  }
  action(root, '.rwin-foot .copy', 'copy');
  action(root, '.rwin-foot .btn.ghost', 'edit');
  action(root, '[data-act="to-compact"]', 'back_compact');
  action(root, '.winctl .close', 'dismiss');
  action(root, '.rail > button', 'regenerate');
  for (const [index, mode] of ['compare', 'refine', 'guard'].entries()) {
    action(root, `.rwin-head .seg button:nth-child(${index + 1})`, 'review', { mode });
  }
  for (const [index, item] of [...root.querySelectorAll('.rc:not(.orig)')].entries()) {
    item.dataset.act = 'select_candidate';
    item.dataset.args = JSON.stringify({ index });
  }
  if (model.manual) manualizeReview(kit, root.querySelector('.rwin'));
  return root;
}

// The footer advertises "Enter replace" (only when Replace is enabled) and "Esc back to compact".
// Kept out of the DOM: the rendered surface must stay identical to the kit builder.
review.keys = { enter: '.rwin-foot [data-act="replace"]', escape: 'back_compact' };
