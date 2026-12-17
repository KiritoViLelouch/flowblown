import { settings } from './settings.js';
import { action, fragment } from './shared.js';

export function memory(kit, model) {
  const { page, state } = model;
  if (!model.build && ['auth', 'pending', 'failed', 'revoked'].includes(state)) {
    const root = fragment(`<div class="group">${kit.memoryPermission(state)}</div>`);
    action(root, '.perm .side .toggle, .perm button', 'settings', { page: 'privacy' });
    return root;
  }
  if (!model.build && state === 'empty') return fragment(kit.emptyMemory());
  if (state === 'revoke-dialog') return fragment(kit.revokeDialog());
  if (state === 'revoke-toast') return fragment(kit.revokeToast());
  const root = settings(kit, model);
  const review = root.querySelector('[data-portrait-import=review]');
  if (review) {
    const save = review.querySelector('[data-act=portrait_import_save]');
    const refresh = () => { save.disabled = !review.querySelector('[data-impression-include]:checked'); };
    review.addEventListener('change', refresh);
    review.addEventListener('click', event => {
      const remove = event.target.closest('[data-impression-remove]');
      if (!remove) return;
      const row = remove.closest('[data-impression-preview]');
      const next = row.nextElementSibling?.querySelector('[data-impression-include]');
      row.remove();
      refresh();
      (next || review.querySelector('[data-impression-include], [data-act=portrait_import_cancel]'))?.focus();
    });
    refresh();
  }
  const rules = root.querySelectorAll('[data-rule]');
  const details = root.querySelectorAll('[data-rule-detail]');
  rules.forEach((item, index) => item.addEventListener('click', () => {
    rules.forEach((row, i) => row.classList.toggle('on', i === index));
    details.forEach((detail, i) => { detail.hidden = i !== index; });
  }));
  action(root, '.tabs > span:first-child', 'memory_view', { state: 'prefs' });
  action(root, '.tabs > span:nth-child(2)', 'memory_view', { state: 'examples' });
  return root;
}
