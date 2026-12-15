import { action, fragment } from './shared.js';

// B2-18 inlines this two-item menu instead of defining a builder.
export function menu({ I, t }, { kept_minutes }) {
  const root = fragment(`<div class="float menu glass-fx">
        <div class="mi on">${I('history')}<span class="grow">${t('Reopen last result', '重新打开上次结果')}</span><span class="k">${t(`${kept_minutes} min ago`, `${kept_minutes} 分钟前`)}</span></div>
        <div class="mi">${I('general')}<span class="grow">${t('Settings', '设置')}</span></div></div>`);
  action(root, '.mi:first-child', 'reopen');
  action(root, '.mi:last-child', 'settings');
  return root;
}
