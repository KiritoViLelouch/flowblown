import { escape, fragment } from '../surfaces/shared.js';
import { product } from '../product.js';
import { shortcutGuide } from './shortcut-controls.js';

// A1 · generic notice toast. The shell is the kit outcome toast; the app decides auto-hide.
const LEVELS = {
  info: { icon: 'sparkle-solo', color: 'cyan' },
  ok: { icon: 'check', color: 'success' },
  warn: { icon: 'warning', color: 'warning' },
  err: { icon: 'warning', color: 'danger' },
};
const ACTIONS = new Set(['undo', 'copy', 'settings']);

export function notice(kit, { level = 'info', text = '', action, shortcut, guide } = {}) {
  const { I, t } = kit;
  if (guide) return fragment(shortcutGuide(kit, guide));
  if (shortcut) return fragment(kit.tip(t('Optimize selection', '优化选中文本') + ' ' + kit.kbd(shortcut.map(escape))));
  const tone = LEVELS[level] ?? LEVELS.info;
  const intent = action && ACTIONS.has(action.intent) ? action.intent : '';
  const label = action?.label ? escape(action.label) : '';
  const button = intent && label
    ? `<button class="btn ghost sm" data-act="${intent}">${label}</button>`
    : '';
  return fragment(`<div class="float toast glass-fx"><span class="t-ico">${I(tone.icon).replace('<svg ' , `<svg style="color:var(--${tone.color})" `)}</span><span class="msg">${escape(text)}</span><span class="acts">${button}<button class="icon-btn" aria-label="${t('Dismiss', '关闭')}" title="${t('Dismiss', '关闭')}" data-act="dismiss">${I('close', 's16')}</button></span></div>`);
}

// A2 · confirmation dialog following the kit revokeDialog pattern; Enter accepts, Esc cancels.
export function confirm(kit, { message = '', label, danger = false } = {}) {
  const { I, t } = kit;
  const body = escape(message).split('\n').join('<br>');
  const accept = escape(label || t('Confirm', '确认'));
  return fragment(`<div class="float dialog glass-fx"><h3>${I('warning')}${escape(product.name)}</h3><p>${body}</p><div class="acts"><button class="btn secondary" data-act="dismiss">${t('Cancel', '取消')}</button><button class="btn ${danger ? 'danger' : 'primary'}" data-act="accept">${accept}</button></div></div>`);
}

confirm.keys = { enter: '[data-act="accept"]', escape: 'dismiss' };
