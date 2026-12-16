import { escape, fragment } from './shared.js';

export function toast(kit, { kind, app, copied, undo_token, dismissible, reason }) {
  const root = fragment(kit.outcome(kind, escape(app), false, copied));
  const { t } = kit;
  const reasons = {
    window_unavailable: t('Couldn’t return to the original window.', '无法返回原窗口。'),
    editor_changed: t('Focus moved away from the original field.', '焦点已离开原输入框。'),
    selection_changed: t('The original selection changed.', '原选区已变化。'),
    content_changed: t('The original field’s text changed.', '原输入框的文本已变化。'),
    scope_unverified: t('This field doesn’t expose a verifiable selection.', '此输入框未提供可安全确认的选区。'),
    capacity: t('The result exceeds the input field’s limit.', '结果超过输入框容量。'),
    clipboard_busy: t('The clipboard is busy.', '剪贴板正被占用。'),
    clipboard_changed: t('The clipboard changed during replacement.', '剪贴板在替换过程中已变化。'),
    clipboard_unsupported: t('The existing clipboard contents couldn’t be preserved.', '无法安全保留剪贴板中的现有内容。'),
    unchanged: t('The original text and selection stayed unchanged.', '原文和选区保持不变。'),
    readback_unavailable: t('Couldn’t verify the write. Check the editor before pasting.', '无法确认写入结果，粘贴前请检查编辑器。'),
    readback_mismatch: t('The editor returned different text or cursor position. Check before pasting.',
      '读回的文本或光标位置与预期不符，粘贴前请检查编辑器。'),
    write_error: t('An error interrupted the write. Check the editor before pasting.', '写入时出现错误，粘贴前请检查编辑器。'),
  };
  if (Object.hasOwn(reasons, reason)) {
    const retained = copied ? t(' The result is on the clipboard.', '结果已保留在剪贴板。') : '';
    root.querySelector('.msg').textContent = reasons[reason] + retained;
  }
  if (kind === 'unconfirmed' && !copied) {
    const copyActions = fragment(kit.outcome('copyonly', escape(app), false, false)).querySelector('.acts');
    root.querySelector('.acts').replaceWith(copyActions);
  }
  if (kind === 'verified' && !undo_token) {
    root.querySelector('[data-act="undo"]')?.remove();
    root.querySelector('[data-undo-t]')?.remove();
  }
  if (dismissible) root.querySelector('.acts')?.append(fragment(
    `<button class="icon-btn" data-act="dismiss" aria-label="${kit.t('Close', '关闭')}">${kit.I('close')}</button>`));
  return root;
}
