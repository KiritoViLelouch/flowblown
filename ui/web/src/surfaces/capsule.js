import { fragment } from './shared.js';
import { entry, wireCapsule } from '../additions/entry.js';

export function capsule(kit, model) {
  if (model.selection_prompt) {
    const confirm = model.selection_prompt === 'confirm';
    const text = confirm
      ? kit.t(`Selected ${model.selection_chars} characters`, `已选中 ${model.selection_chars} 个字符`)
      : kit.t('No text selected', '当前未选中文字');
    const primary = confirm ? kit.t('Optimize selection', '优化所选文字') : kit.t('Select entire field', '全选当前输入框');
    const secondary = confirm ? kit.t('Cancel', '取消') : kit.t('I’ll select the text', '让我自己选');
    const intent = confirm ? 'optimize_selected_field' : 'select_current_field';
    const view = fragment(`<section class="capsule fb-selection-prompt" data-selection-prompt="${model.selection_prompt}">
      <span>${text}</span><div class="fb-selection-actions">
        <button class="btn secondary sm" data-act="dismiss">${secondary}</button>
        <button class="btn primary sm" data-act="${intent}" ${confirm ? 'disabled' : ''}>${primary}</button>
      </div></section>`);
    if (confirm) {
      const button = view.querySelector('[data-act="optimize_selected_field"]');
      setTimeout(() => { button.disabled = false; }, model.selection_delay_ms);
    }
    return view;
  }
  if (model.entry_side) return entry(kit, model, true);
  const root = fragment(kit.capsule({ ...model, settings: true }));
  wireCapsule(kit, root, model);
  return root;
}
