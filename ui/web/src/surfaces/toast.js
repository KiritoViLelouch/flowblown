import { escape, fragment } from './shared.js';

export function toast(kit, { kind, app, copied, undo_token, dismissible }) {
  const root = fragment(kit.outcome(kind, escape(app), false, copied));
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
