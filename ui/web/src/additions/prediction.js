import { fragment, escape } from '../surfaces/shared.js';

// Existing opt-in next-message preview. The shell keeps the originating editor focused.
export function prediction({ t, I }, { text, can_insert }) {
  return fragment(`<div class="float dialog glass-fx" role="dialog">
    <h3>${I('sparkle-solo')}${t('Next message', '下一条消息')}</h3>
    <p style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:180px;overflow:auto">${escape(text || t('No prediction', '暂无预测'))}</p>
    <div class="acts">
      <button class="btn ghost" data-act="dismiss">${t('Close','关闭')}</button>
      ${text ? `<button class="btn secondary" data-act="copy">${t('Copy','复制')}</button>
      <button class="btn primary" data-act="insert" ${can_insert ? '' : 'disabled'}>${t('Insert','插入')}</button>` : ''}
    </div></div>`);
}
