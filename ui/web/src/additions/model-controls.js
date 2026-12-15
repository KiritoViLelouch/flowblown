// Live Models and Shortcuts page bodies for the kit settings window.
// The shell passes the kit instance and a real view model; every dynamic
// string is escaped, and controls carry data-act/data-change for the host.
import { escape } from '../surfaces/shared.js';
import { bindingRows, dotHelp } from './shortcut-controls.js';

const PROVIDER_NAMES = {
  opencode: 'OpenCode Go', gemini: 'Google Gemini', openai: 'OpenAI',
  anthropic: 'Anthropic', deepseek: 'DeepSeek',
};
const providerName = id => PROVIDER_NAMES[id] ?? id ?? '';

const args = (name, value) => `data-act="set_preference" data-args="${escape(JSON.stringify({ name, value }))}"`;

function pageHead(kit, title, desc, actions = '') {
  return `<header class="page-head with-actions"><div><div class="t-title">${title}</div><div class="t-desc">${desc}</div></div><span class="grow"></span>${actions}</header>`;
}
function section(kit, title, body, aside = '') {
  return `<section class="section po-data"><div class="section-head"><span class="t-subtitle">${title}</span>${aside ? `<span class="t-desc">${aside}</span>` : ''}</div>${body}</section>`;
}
function row(kit, label, desc, ctl, lead = '', extra = '') {
  return `<div class="row ${extra}">${lead ? `<div class="lead">${kit.I(lead)}</div>` : ''}<div class="text"><div class="label">${label}</div>${desc ? `<div class="t-desc">${desc}</div>` : ''}</div><div class="ctl">${ctl}</div></div>`;
}
function actionToggle(kit, on, disabled, name, value) {
  const html = kit.toggle(!!on, !!disabled);
  return disabled ? html : html.replace('<span ', `<span ${args(name, value)} `);
}
function actionSeg(kit, labels, index, name, values) {
  let i = 0;
  return kit.seg(labels, index).replace(/<button /g, () => {
    const value = values[i++];
    return value === undefined ? '<button ' : `<button ${args(name, value)} `;
  });
}
function keys(kit, value) {
  const parts = String(value ?? '').split('+').map(part => part.trim()).filter(Boolean);
  return parts.length ? kit.kbd(parts.map(part => escape(part))) : `<span style="color:var(--text-3)">${kit.t('Not set', '未设置')}</span>`;
}
function select(attrs, options, selected) {
  return `<select class="field" ${attrs}>${options.map(option => {
    const isSelected = option.value === selected;
    return `<option value="${escape(option.value)}"${isSelected ? ' selected' : ''}>${escape(option.label)}</option>`;
  }).join('')}</select>`;
}

export function models(kit, data = {}) {
  const { t, I } = kit;
  const catalog = Array.isArray(data.catalog) ? data.catalog : [];
  const slots = Array.isArray(data.slots) ? data.slots : [];
  const same = !!data.same_model;

  const modelOptions = catalog.map(entry => ({
    value: String(entry.id ?? ''),
    label: `${entry.title ?? entry.id ?? ''} — ${providerName(entry.provider)}`,
  }));
  const details = [
    { value: 'quick', label: t('Concise', '简略') },
    { value: 'deep', label: t('Detailed', '详细') },
  ];

  const slotRows = slots.map((slot, index) => {
    const current = String(slot.model ?? '');
    const options = modelOptions.slice();
    if (current && !options.some(option => option.value === current)) {
      options.unshift({ value: current, label: current });
    }
    const modelDisabled = same && index > 0;
    const detailDisabled = same;
    const modelSelect = select(
      `data-change="slot_model" data-index="${index}" aria-label="${escape(t('Model', '模型'))}"${modelDisabled ? ' disabled' : ''}`,
      options, current);
    const detailSelect = select(
      `data-change="slot_detail" data-index="${index}" aria-label="${escape(t('Detail', '详细程度'))}"${detailDisabled ? ' disabled' : ''}`,
      details, String(slot.detail ?? 'quick'));
    return row(kit, t(`Slot ${index + 1}`, `槽位 ${index + 1}`), '',
      `<div style="display:flex;gap:8px;flex-wrap:wrap">${modelSelect}${detailSelect}</div>`,
      '', modelDisabled ? 'disabled' : '');
  }).join('');

  const groups = new Map();
  for (const entry of catalog) {
    const key = String(entry.provider ?? '');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(entry);
  }
  const providerGroups = [...groups].map(([provider, entries]) => {
    const keyed = entries.some(entry => entry.configured);
    const name = providerName(provider) || t('Unknown provider', '未知供应商');
    const items = entries.map(entry => row(
      kit,
      escape(entry.title ?? entry.id ?? ''),
      `<span class="t-caption">${escape(entry.id ?? '')}${entry.metrics ? ` · ${escape(entry.metrics)}` : ''}</span>`,
      kit.chip(entry.configured ? t('Key configured', '已配置密钥') : t('No key', '未配置密钥'),
        entry.configured ? 'success' : 'neutral'),
    )).join('');
    return `<details class="group" style="margin-bottom:10px">
      <summary style="display:flex;align-items:center;gap:8px;padding:8px 4px;cursor:pointer">
        ${I('providers')}<span class="label">${escape(name)}</span>
        <span class="t-caption">${entries.length}</span><span class="grow"></span>
        ${kit.chip(keyed ? t('Key configured', '已配置密钥') : t('No key', '未配置密钥'),
          keyed ? 'success' : 'neutral')}
      </summary>${items}</details>`;
  }).join('');

  const diversify = slots.length > 1 && !same
    ? `<button class="btn ghost sm" data-act="diversify">${I('sparkle-solo')}${t('Diversify models', '模型多样化')}</button>`
    : '';
  const refresh = `<button class="btn ghost sm" data-act="refresh_models">${I('refresh')}${t('Refresh', '刷新')}</button>`;

  return pageHead(kit, t('Models', '模型'),
    t('Choose which models generate candidates. Benchmarks appear only after a real run.', '选择用于生成候选的模型。基准结果仅在真实运行后显示。'))
    + section(kit, t('Candidate slots', '候选槽位'),
      slotRows || `<div class="t-caption" style="padding:4px 2px">${t('No model slots configured.', '尚未配置候选槽位。')}</div>`,
      same ? t('One model, two versions', '同一模型，两条版本') : diversify)
    + section(kit, t('Provider groups', '供应商分组'),
      catalog.length
        ? providerGroups
        : `<div class="t-caption" style="padding:4px 2px">${t('No models available.', '暂无可用模型。')}</div>`,
      refresh);
}

export function shortcuts(kit, data = {}) {
  const { t, I } = kit;
  const side = String(data.mouse_side_button ?? 'off');
  const trigger = String(data.trigger_mode ?? 'hybrid');
  const overlay = String(data.overlay_mode ?? 'compact');
  const uia = !!data.uia;
  const sideLabels = [t('Off', '关闭'), t('Back (XBUTTON1)', '后退 (XBUTTON1)'), t('Forward (XBUTTON2)', '前进 (XBUTTON2)')];
  const sideValues = ['off', 'xbutton1', 'xbutton2'];
  const triggerLabels = [
    t('Inline', '行内'), t('Docked', '停靠'),
    t('Hybrid', '混合'),
    t('Shortcut', '仅快捷键'), t('Edge capsule', '边缘胶囊'),
  ];
  const triggerValues = ['inline', 'docked', 'hybrid', 'shortcut', 'legacy'];
  const overlayLabels = [t('Compact', '紧凑'), t('Expanded', '展开')];
  const overlayValues = ['compact', 'expanded'];
  return pageHead(kit, t('Shortcuts', '快捷键'),
    t('Keyboard and mouse entry points.', '键盘与鼠标入口。'))
    + `<div class="banner info" style="margin:0 0 12px">${I('info')}<span class="grow">${t('Side-button changes apply after a restart.', '侧键的更改将在重启后生效。')}</span></div>`
    + dotHelp(kit, data, keys)
    + section(kit, t('Global shortcuts', '全局快捷键'),
      `<div class="group">${bindingRows(kit, data, { args, keys, row })}</div>`)
    + section(kit, t('Mouse', '鼠标'),
      `<div class="group">
        ${row(kit, t('Side button', '侧键'), t('Click to optimize the selection. Applies after a restart.', '单击以优化选中文本。重启后生效。'),
          actionSeg(kit, sideLabels, Math.max(0, sideValues.indexOf(side)), 'mouse_side_button', sideValues), 'mouse')}
        ${row(kit, t('Suppress original button action', '拦截侧键原有动作'),
          t('Prevent navigation when optimizing.', '优化时阻止浏览器前进或后退。'),
          actionToggle(kit, data.swallow_side_button, false, 'swallow_side_button', !data.swallow_side_button), 'mouse')}
      </div>`, t('Changes apply after restart.', '重启后生效。'))
    + section(kit, t('Trigger and overlay', '触发与面板'),
      `<div class="group">
        ${row(kit, t('Floating entry', '悬浮入口'), t('How the optimizer appears while you type.', '输入时优化器的显示方式。'),
          actionSeg(kit, triggerLabels, Math.max(0, triggerValues.indexOf(trigger)), 'trigger_mode', triggerValues), 'hybrid')}
        ${row(kit, t('Result panel', '结果面板'), t('Compact keeps the panel beside the text; expanded shows the full review.', '紧凑模式在文本旁显示面板；展开模式显示完整审阅。'),
          actionSeg(kit, overlayLabels, Math.max(0, overlayValues.indexOf(overlay)), 'overlay_mode', overlayValues), 'window')}
        ${row(kit, t('UI Automation', 'UI 自动化'), t('Finds the active text field. When off, legacy capsule options are unavailable.', '用于定位当前输入框。关闭后，旧版胶囊选项不可用。'),
          kit.chip(uia ? t('Available','可用') : t('Unavailable','不可用'), uia ? 'success' : 'warning'), 'dot-inline')}
      </div>`)
    + (trigger === 'legacy' ? section(kit, t('Edge capsule', '边缘胶囊'),
      `<div class="group">
        ${row(kit, t('Show legacy edge capsule', '显示旧版边缘胶囊'), t('Open the Optimize capsule directly.', '直接显示优化胶囊。'),
          actionToggle(kit, data.chip_enabled, !uia, 'chip_enabled', !data.chip_enabled), 'dock-edge', '')}
        ${row(kit, t('Show only on hover', '仅悬停时显示'), t('Focus a writable field, then pause the pointer inside. Turn off to show it on focus.', '聚焦可写输入框后将鼠标停在框内。关闭此项时，聚焦即可显示。'),
          actionToggle(kit, data.chip_hover_only, !uia, 'chip_hover_only', !data.chip_hover_only), 'eye-off')}
      </div>`, uia ? '' : t('Requires UI Automation.', '需要开启 UI 自动化。')) : '')
    + section(kit, t('Prediction', '预测'),
      `<div class="group">
        ${row(kit, t('Predict next message', '预测下一条消息'),
          t('Uses model tokens only when requested.', '仅在主动请求时消耗模型额度。'),
          actionToggle(kit, data.prediction, false, 'prediction', !data.prediction), 'chat')}
      </div>`);
}
