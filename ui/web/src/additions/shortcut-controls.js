// A recorder exists only in the focused Settings page. No keyboard hook.
import { escape } from '../surfaces/shared.js';

const letters = [...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'];
const prefixes = ['Win+Alt', 'Ctrl+Shift+Alt'];
const quit = 'Ctrl+Shift+Alt+Q';

export function shortcutGuide(kit, guide) {
  const { t, I } = kit;
  const labels = [
    ['optimize', t('Optimize selection', '优化选中文本'), 'sparkle-solo'],
    ['capsule', t('Expand capsule', '展开胶囊'), 'hybrid'],
    ['reopen', t('Reopen result', '重开上次结果'), 'history'],
    ['settings', t('Settings', '打开设置'), 'general'],
    ['quit', t('Quit FlowBlown', '退出 FlowBlown'), 'close'],
  ];
  const rows = labels.map(([name, title, icon]) => {
    const state = name === 'quit' ? (guide.exit_ready ? 'active' : 'inactive') : guide.states[name];
    const value = name === 'quit' ? quit : guide.shortcuts[name];
    const updating = name !== 'quit' && guide.updating;
    const noResult = name === 'reopen' && !guide.has_result;
    const enabled = state === 'active' && !!value && !updating && !noResult;
    const note = updating ? t('Checking…', '正在检查…')
      : state === 'unset' ? t('Unbound', '未绑定')
      : state === 'in_use' ? t('In use', '已占用')
      : state !== 'active' ? t('Inactive', '未注册')
      : noResult ? t('No result', '暂无结果')
      : name === 'capsule' && guide.fallback ? t('Alternate', '备用键') : '';
    const keys = value && state !== 'unset' ? kit.kbd(value.split('+').map(escape)) : '';
    const args = escape(JSON.stringify({ action: name, token: guide.token }));
    const ariaShortcut = enabled ? `aria-keyshortcuts="${escape(value.replace('Win+', 'Meta+').replace('Ctrl+', 'Control+'))}"` : '';
    return `<button type="button" class="fb-key-row" data-binding-state="${escape(state)}" data-key="${name}"
      data-act="shortcut_action" data-args="${args}" ${ariaShortcut} ${enabled ? '' : 'disabled'}>
      ${I(icon, 's16')}<span>${title}</span>
      <span class="fb-key-chord" aria-hidden="true">${keys}</span>${note ? `<small>${note}</small>` : ''}</button>`;
  }).join('');
  return `<div class="float toast fb-key-guide glass-fx" role="group" aria-label="${t('Shortcuts', '快捷键')}">
    <div class="fb-key-head"><strong>${t('Shortcut guide', '快捷键速查')}</strong>
    <button class="icon-btn" aria-label="${t('Dismiss', '关闭')}" data-act="dismiss">${I('close', 's16')}</button></div>
    ${rows}
    <div class="fb-key-foot">
      <div>${t('Click a row or press its shortcut. The quit shortcut is for emergencies.', '点击一行或按对应的组合键。退出组合键用于紧急退出。')}</div>
      <div>${t('Drag the dot to move it. Right-click again to close.', '按住圆点可拖动，再次右击可收起。')}</div>
    </div>
  </div>`;
}

export function bindingRows(kit, data, { args, keys, row }) {
  const { t } = kit;
  const states = data.shortcut_states;
  const assigned = data.shortcuts ?? {};
  const busy = data.shortcut_result === 'pending';
  const options = [
    ['optimize', t('Optimize selection', '优化选中文本'), 'sparkle-solo'],
    ['capsule', t('Show capsule', '展开优化胶囊'), 'hybrid'],
    ['reopen', t('Reopen last result', '重新打开上次结果'), 'history'],
    ['settings', t('Open settings', '打开设置'), 'general'],
    ['predict', t('Predict next message', '预测下一条消息'), 'chat'],
  ];
  const statuses = {
    active: t('Active', '生效中'), in_use: t('Unavailable. Choose another shortcut.', '不可用，请换一个组合'),
    unset: t('Not set', '未设置'), inactive: t('Not registered', '未注册'),
  };
  const notices = {
    pending: t('Checking availability…', '正在检查快捷键…'),
    saved: t('Shortcuts updated.', '快捷键已更新。'),
    duplicate: t('Another PO action already uses that shortcut.', 'PO 的其他操作已使用这个组合。'),
    reserved: t('Reserved shortcut. Previous settings kept.', '该组合已保留，原快捷键不变。'),
    invalid: t('Choose Win + Alt or Ctrl + Shift + Alt and a letter.', '请使用 Win + Alt 或 Ctrl + Shift + Alt 加一个字母。'),
    in_use: t('Windows could not register that combination. Previous settings kept.', 'Windows 未能注册该组合，原快捷键不变。'),
    write_failed: t('Settings could not be saved. Previous shortcuts kept.', '未能保存设置，原快捷键不变。'),
    unavailable: t('Shortcut service unavailable.', '快捷键服务不可用。'),
  };
  const preset = (name, title) => `<button class="${data.shortcut_preset === name ? 'on' : ''}"
    aria-pressed="${data.shortcut_preset === name}" ${busy ? 'disabled' : ''} ${args('shortcut.preset', name)}>${title}</button>`;
  const selector = states ? row(kit, t('Shortcut preset', '快捷键方案'),
    data.shortcut_preset === 'custom' ? t('Custom', '自定义') : t('Select a shortcut below to change it.', '点击下方按键组合可单独修改。'),
    `<span class="seg">${preset('recommended', t('Win + Alt · default', 'Win + Alt · 默认'))}${preset('previous', t('Previous', '原快捷键'))}</span>`)
    + (notices[data.shortcut_result] ? `<div role="status" class="field-msg po-binding-result ${busy ? '' : data.shortcut_result === 'saved' ? 'ok' : 'err'}">${notices[data.shortcut_result]}</div>` : '') : '';
  const bindings = options.filter(([name]) => name in assigned).map(([name, title, icon]) => {
    const value = assigned[name];
    const keycaps = keys(kit, value);
    if (!states) return row(kit, title, '', `<span class="field">${keycaps}</span>`, icon);
    const status = states[name];
    const fallback = name === 'capsule' && data.capsule_fallback && status === 'active';
    const description = fallback ? t('Win + Alt + P in use. Alternate active.', 'Win + Alt + P 已占用，备用键生效中') : statuses[status] || '';
    const hint = `<span class="po-binding-state ${fallback || status === 'in_use' ? 'conflict' : ''}">${description}</span>`;
    const recorder = `<div class="po-binding" data-binding="${name}">
      <button type="button" class="field po-record" aria-expanded="false" aria-label="${title} · ${escape(value || statuses.unset)}" ${busy ? 'disabled' : ''}>${keycaps}</button>
      <div class="po-capture" hidden>
        <span class="t-desc" role="status">${t('Press a combination, or select it below. Esc cancels.', '请按组合键，也可在下方选择。Esc 取消。')}</span>
        <div class="po-bar">
          <select class="field" aria-label="${t('Modifier keys', '组合前缀')}" data-modifier>
          ${prefixes.map(prefix => `<option ${value?.startsWith(prefix + '+') ? 'selected' : ''}>${prefix}</option>`).join('')}</select>
          <select class="field" aria-label="${t('Letter', '字母')}" data-letter>
          <option value="">${t('Key', '按键')}</option>${letters.map(key => `<option>${key}</option>`).join('')}</select>
        </div>
        <div class="po-bar">${['capsule','reopen','predict'].includes(name) ? `<button type="button" class="link" ${args('shortcut.' + name, '')}>${t('Unassign', '取消绑定')}</button>` : ''}
          <button type="button" class="link po-cancel">${t('Cancel', '取消')}</button></div>
      </div></div>`;
    return row(kit, title, hint, recorder, icon);
  }).join('');
  const emergency = states ? row(kit, t('Emergency exit', '紧急退出'), t('Fixed for safety.', '固定快捷键，不可更改。'),
    `<span class="field po-quit">${keys(kit, quit)}</span>`, 'warning') : '';
  return selector + bindings + emergency;
}

function triggerHelp({ t }, data) {
  if (data.trigger_mode !== 'legacy') return '';
  const active = data.shortcut_states?.settings === 'active' ? data.shortcuts?.settings : '';
  const help = !data.uia || !data.chip_enabled
    ? t('Check UI Automation and turn on the edge capsule below.', '请检查 UI 自动化状态，并在下方启用边缘胶囊。')
    : data.chip_hover_only
    ? t('Focus a writable field and pause the pointer inside it.', '聚焦可写输入框，将鼠标停在框内即可显示边缘胶囊。')
    : t('Focus a writable field to show the capsule by its edge.', '聚焦可写输入框，胶囊会出现在输入框边缘。');
  return help + ' ' + (active
    ? t('Settings', '打开设置') + ' ' + escape(active)
    : t('Check the Settings shortcut above.', '请检查上方的设置快捷键。'));
}

export function dotHelp(kit, data, keys) {
  const { t } = kit;
  const statuses = {
    inline: t('Last position · beside the field', '最近位置 · 输入框旁'),
    docked: t('Last position · right edge of screen', '最近位置 · 屏幕右侧'),
    manual: t('Automatic dot disabled', '当前模式不自动显示圆点'),
    full_screen: t('Hidden in full screen', '全屏时隐藏'),
    ime: t('Hidden during composition', '输入法选词时隐藏'),
    no_room: t('Not enough space. Try Hybrid.', '输入框旁空间不足，请试用混合模式。'),
    unavailable: t('Field detection unavailable', '输入框检测不可用'),
    blocked: t('No eligible editor detected', '暂未检测到支持的输入框'),
    waiting: t('Waiting for an editor', '等待进入输入框'),
  };
  const disabled = ['shortcut','legacy'].includes(data.trigger_mode);
  const status = data.trigger_mode === 'legacy'
    ? t('Legacy edge capsule', '旧版边缘胶囊')
    : statuses[disabled ? 'manual' : data.dot_status] ?? statuses.waiting;
  const key = data.shortcut_states?.capsule === 'active' ? data.shortcuts?.capsule : '';
  const how = triggerHelp(kit, data) || (disabled ? t('Select Hybrid under Trigger and overlay to enable the dot.', '在下方的「触发与面板」选择「混合」即可启用圆点。') :
    t('Click the dot to expand, drag it to move or right-click it for shortcuts.',
      '在可写输入框旁或屏幕右侧找圆点。单击展开，按住拖动，右击查看快捷键。'));
  return `<div class="notice po-dot-help">${kit.I('sparkle-solo')}<div><b>${status}</b><div>${how}</div>
    ${key ? `<div>${t('To open the capsule without sending text, press', '也可直接展开胶囊，不发送文字')} ${keys(kit, key)}</div>` : ''}
    <div class="t-desc">${t('Hidden for password and read-only fields, full screen and IME composition.', '密码框、只读框、全屏和输入法选词时隐藏。')}</div></div></div>`;
}

export function listenForBinding(root, send, chinese) {
  const close = block => {
    if (!block) return;
    block.querySelector('.po-capture').hidden = true;
    block.querySelector('.po-record').setAttribute('aria-expanded', 'false');
  };
  const submit = (block, combo) => {
    const label = block.querySelector('[role=status]');
    if (combo === quit || /^Win\+Alt\+[DKRGTBMV]$/.test(combo)) {
      label.textContent = chinese() ? '此组合已保留。请选择其他按键。' : 'Reserved. Choose a different key.';
      return;
    }
    send('set_preference', { name: 'shortcut.' + block.dataset.binding, value: combo });
  };
  root.addEventListener('click', event => {
    const clicked = event.target.closest('.po-binding');
    const previous = root.querySelector('.po-record[aria-expanded=true]')?.closest('.po-binding');
    if (previous && clicked !== previous) close(previous);
    if (event.target.closest('.po-cancel')) {
      close(clicked);
      clicked.querySelector('.po-record').focus();
    }
    const record = event.target.closest('.po-record');
    if (!record) return;
    if (record.getAttribute('aria-expanded') === 'true') return close(clicked);
    record.setAttribute('aria-expanded', 'true');
    clicked.querySelector('.po-capture').hidden = false;
    clicked.querySelector('[data-letter]').value = '';
    record.focus();
    clicked.scrollIntoView({block: 'nearest'});
  });
  root.addEventListener('keydown', event => {
    const block = event.target.closest('.po-binding');
    if (!block || block.querySelector('.po-capture').hidden || event.isComposing) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      close(block);
      block.querySelector('.po-record').focus();
      return;
    }
    if (!event.target.matches('.po-record') || event.key === 'Tab') return;
    event.preventDefault();
    event.stopPropagation();
    if (event.repeat || ['Control', 'Meta', 'Alt', 'Shift'].includes(event.key)) return;
    const prefix = event.altKey && event.metaKey && !event.ctrlKey && !event.shiftKey ? prefixes[0]
      : event.altKey && event.ctrlKey && event.shiftKey && !event.metaKey ? prefixes[1] : '';
    if (prefix && /^Key[A-Z]$/.test(event.code)) submit(block, prefix + '+' + event.code.slice(-1));
    else block.querySelector('[role=status]').textContent = chinese()
      ? '可用 Win + Alt 或 Ctrl + Shift + Alt 加一个字母。'
      : 'Use Win + Alt or Ctrl + Shift + Alt and a letter.';
  });
  root.addEventListener('change', event => {
    if (!event.target.matches('[data-letter]') || !event.target.value) return;
    const block = event.target.closest('.po-binding');
    submit(block, block.querySelector('[data-modifier]').value + '+' + event.target.value);
    event.target.value = '';
  });
}
