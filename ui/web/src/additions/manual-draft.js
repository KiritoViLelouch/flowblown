import { escape } from '../surfaces/shared.js';

const PROVIDERS = { opencode: 'OpenCode Go', gemini: 'Google Gemini', openai: 'OpenAI', anthropic: 'Anthropic', deepseek: 'DeepSeek' };
const BUSY = new Set(['opening', 'recording', 'transcribing', 'installing']);
const INSTALL_STATES = new Set(['uninstalled', 'incompatible', 'install_failed']);
let previousVoiceState;

const providerName = id => PROVIDERS[id] ?? String(id ?? '');

export function voiceMessage(kit, state) {
  const { t } = kit;
  return ({
    recording: [t('Recording · Stops at 60 s', '录音中 · 满 60 秒自动停止'), 'busy'],
    added: [t('Added locally. Edit before sending.', '已在本机追加到草稿，可继续编辑，尚未发送。'), 'ok'],
    cancelled: [t('Recording cancelled. Your draft is unchanged.', '已取消录音，原稿保留。'), ''],
    denied: [t('Microphone access is blocked. Allow desktop apps in Windows Settings → Privacy & security → Microphone, then try again.', '无法使用麦克风。请在 Windows 设置 → 隐私和安全性 → 麦克风中允许桌面应用访问，然后重试。'), 'error'],
    no_device: [t('No microphone found. Check your default input device, then try again.', '未找到麦克风。请检查默认输入设备后重试。'), 'error'],
    busy: [t('The microphone is busy. Close other recording apps and try again.', '麦克风正被占用。请关闭其他录音程序后重试。'), 'error'],
    too_short: [t('Recording was too short and wasn’t transcribed. Record a little longer, then stop.', '录音太短，未转写。请延长录音后再停止。'), 'error'],
    quiet: [t('No clear speech was detected, so nothing was added. Move closer to the microphone and record again.', '没有听到清晰语音，未追加。请靠近麦克风后重新录音。'), 'error'],
    capture_failed: [t('Couldn’t capture audio. Your draft is unchanged. Check the microphone and record again.', '未能采集音频，原稿保留。请检查麦克风后重新录音。'), 'error'],
    missing: [t('The main program’s transcription component is missing. Re-extract the complete FlowBlown package, then record again.', '缺少主程序的转写组件。请重新完整解压 FlowBlown 主包后再录音。'), 'error'],
    uninstalled: [t('No offline voice pack. Type here or try Win + H (Microsoft Azure, online).', '未安装离线语音包。可直接打字，或在框内试用 Win + H（微软 Azure 在线识别）。'), ''],
    incompatible: [t('Incompatible voice pack. Choose the matching ZIP or .bin file. Your draft is safe.', '语音包版本或校验不符，请重新选择配套的 ZIP 或 .bin 文件。原稿已保留。'), 'error'],
    install_failed: [t('Couldn’t install the voice pack. Your draft is unchanged. Choose the ZIP or downloaded .bin file again, or keep typing.', '语音包安装失败，原稿保留。请重新选择 ZIP 或已下载的 .bin 文件，也可继续直接输入。'), 'error'],
    installed: [t('Offline voice pack installed. You can record now.', '离线语音包已导入，可以录音。'), 'ok'],
    timeout: [t('Voice input timed out. Your draft is unchanged. Record again.', '录音或转写超时，原稿保留。请重新录音。'), 'error'],
    engine: [t('Local transcription failed. Your draft is unchanged. Record again.', '本机转写引擎出错，原稿保留。请重新录音。'), 'error'],
    full: [t('The draft is at the length limit, so the recording wasn’t added. Your draft is kept. Shorten it and record again.', '草稿已达长度上限，未追加录音。原稿已保留，可删减后重新录音。'), 'error'],
  })[state] ?? ['', ''];
}

export function recordingControls(kit, state, button, startLabel) {
  const { t, I } = kit;
  const cancel = () => button('cancel', t('Cancel', '取消'), 'ghost');
  const busy = label => `<span class="fb-voice-busy t-caption" role="status"><span class="spinner"></span>${label}</span>`;
  if (state === 'recording') {
    return button('stop', `<span class="fb-rec-dot" aria-hidden="true"></span>${t('Stop & transcribe', '停止并转写')}`,
      'secondary', 'fb-voice-stop') + cancel();
  }
  if (state === 'opening') return busy(t('Opening microphone…', '正在打开麦克风…')) + cancel();
  if (state === 'transcribing') return busy(t('Transcribing on this PC…', '正在本机转写…')) + cancel();
  if (state === 'installing') return busy(t('Verifying on this PC…', '正在本机校验…'));
  if (state === 'missing') return '';
  if (INSTALL_STATES.has(state)) {
    return button('install', t('Choose voice pack', '选择语音包'), 'secondary', 'fb-voice-install');
  }
  return button('start', I('mic') + (startLabel ?? t('Start recording', '开始录音')), 'secondary', 'fb-voice-start');
}

export function wireVoiceStatus(kit, status, state, message = voiceMessage(kit, state)) {
  const [text, tone] = message;
  status.textContent = text;
  if (state === 'recording') {
    const started = performance.now();
    const elapsed = status.ownerDocument.createElement('span');
    elapsed.setAttribute('aria-hidden', 'true');
    elapsed.className = 'fb-record-time';
    status.prepend(elapsed);
    const tick = () => {
      if (!elapsed.isConnected) return;
      const seconds = Math.min(60, Math.floor((performance.now() - started) / 1000));
      elapsed.textContent = seconds === 60 ? '01:00' : '00:' + String(seconds).padStart(2, '0');
      if (seconds < 60) setTimeout(tick, 500);
    };
    requestAnimationFrame(tick);
  }
  if (tone) status.dataset.tone = tone;
  else delete status.dataset.tone;
}

function voiceMarkup(kit, data) {
  const { t } = kit;
  const state = data.voice_state;
  if (typeof state !== 'string') return '';
  const token = String(data.manual_token ?? '');
  const args = command => escape(JSON.stringify({ command, token }));
  const button = (command, label, style, css = '') =>
    `<button type="button" class="btn ${style} sm ${css}" data-act="voice_input" data-args="${args(command)}">${label}</button>`;
  const controls = recordingControls(kit, state, button);
  return `<div class="fb-draft-voice">
      ${controls}
      ${state === 'idle' ? `<span class="t-caption fb-draft-voice-hint">${t('Up to 60 s · Model checked locally. Audio stays on this PC.', '最长 60 秒 · 开始前校验模型，录音只在本机转写。')}</span>` : ''}
    </div>
    <div id="fb-draft-voice-status" class="fb-draft-voice-status t-caption" role="status" aria-live="polite" data-state="${escape(state)}"></div>`;
}

export function draftPage(PO, data = {}) {
  const { I, t } = PO;
  const catalog = Array.isArray(data.catalog) ? data.catalog : [];
  const slots = Array.isArray(data.slots) ? data.slots : [];
  const routes = slots.map((slot, index) => {
    const route = catalog.find(entry => entry.id === slot.model);
    return route ? { ...route, slot: index + 1 } : { id: slot.model, title: String(slot.model ?? ''), provider: '', configured: false, slot: index + 1 };
  });
  const ready = routes.length > 0 && routes.every(route => route.configured === true);
  const names = routes.map(route => route.provider
    ? `${providerName(route.provider)} / ${route.title}` : route.title).join(' · ');
  const busy = BUSY.has(data.voice_state);
  const readonly = busy ? ' readonly aria-readonly="true"' : '';
  const disabled = busy ? ' disabled' : '';
  const max = Number.isInteger(data.manual_max) && data.manual_max > 0 ? data.manual_max : 12000;
  const token = String(data.manual_token ?? '');
  const hint = INSTALL_STATES.has(data.voice_state) || data.voice_state === 'missing'
    ? t('Type or paste an idea to get started.', '在这里写下或粘贴你的想法。')
    : t('Type an idea or start recording below.', '写下你的想法，或点击下方“开始录音”。');
  const send = ready
    ? `<button type="button" class="btn primary fb-draft-send" data-act="manual_send" data-args="${escape(JSON.stringify({ token }))}" data-args-from="#fb-draft" data-args-key="text"${disabled}>${I('sparkle-solo')}${t('Send & optimize', '发送并优化')}</button>`
    : `<button type="button" class="btn primary fb-draft-send" data-act="settings" data-args='{"page":"providers"}'${disabled}>${I('lock')}${t('Set up keys', '去配置密钥')}</button>`;
  return `
    <header class="page-head fb-draft-head">
      <div class="t-title">${t('Write a draft', '写草稿')}</div>
      <div class="fb-draft-dest">
        <span class="t-caption">${t('Sends to', '发送到')}</span>
        <strong>${escape(names || t('No model enabled yet', '尚未启用模型'))}</strong>
        <span class="t-caption">${t(`${routes.length} candidates`, `${routes.length} 条候选`)}</span>
        <button type="button" class="link fb-draft-models" data-act="settings" data-args='{"page":"models"}'>${t('Choose in Models', '在“模型”中选择')}${I('chevron-right')}</button>
      </div>
    </header>
    <section class="fb-draft" aria-label="${t('Draft', '草稿')}">
      <div class="fb-draft-box">
        <textarea id="fb-draft" class="fb-draft-input" rows="10" spellcheck="false" autocomplete="off" translate="no" lang="${t('en', 'zh-CN')}"
          aria-label="${t('Draft text', '草稿文本')}"
          placeholder="${escape(hint)}"
          aria-describedby="fb-draft-count fb-draft-voice-status fb-draft-msg"${readonly}></textarea>
        <div class="fb-draft-tools">
          ${voiceMarkup(PO, data)}
          <span class="grow"></span>
          <span id="fb-draft-count" class="t-caption fb-draft-count" aria-live="polite">0 / ${max}</span>
          <button type="button" class="btn ghost sm fb-draft-clear"${disabled}>${I('trash')}${t('Clear', '清空')}</button>
        </div>
        <div id="fb-draft-msg" class="fb-draft-msg t-caption" role="status" aria-live="polite"></div>
      </div>
      <div class="fb-draft-foot">
        ${data.portrait_attestation ? `<label class="po-check fb-draft-note"><input type="checkbox" data-field="portrait_author"${disabled}>${t('I wrote this draft. Learn its style on this PC.', '这是我的原稿，允许在本机学习表达方式。')}</label>` : ''}
        <p class="t-caption fb-draft-note">${t('Drafts last until you quit. “Send & optimize” sends the text and any approved preferences to the models above. Charges may apply.', '草稿暂存到退出。点“发送并优化”才会把文字和已授权的偏好发给上方模型，可能产生费用。')}</p>
        ${send}
      </div>
    </section>`;
}

export function wireDraft(kit, root, model) {
  const data = model.values ?? {};
  const area = root.querySelector('#fb-draft');
  if (!area) return;
  const state = typeof data.voice_state === 'string' ? data.voice_state : '';
  const busy = BUSY.has(state);
  const max = Number.isInteger(data.manual_max) && data.manual_max > 0 ? data.manual_max : 12000;
  const count = root.querySelector('#fb-draft-count');
  const msg = root.querySelector('#fb-draft-msg');
  const status = root.querySelector('#fb-draft-voice-status');
  area.value = typeof data.manual_text === 'string' ? data.manual_text : '';
  area.readOnly = busy;
  if (busy) area.setAttribute('aria-readonly', 'true');
  else area.removeAttribute('aria-readonly');
  if (status) wireVoiceStatus(kit, status, state);
  const length = () => [...area.value].length;
  const refresh = (warnOver = true) => {
    const total = length();
    if (count) {
      count.textContent = `${total} / ${max}`;
      count.classList.toggle('over', total > max);
    }
    if (!msg) return;
    if (warnOver && total > max) {
      msg.textContent = kit.t(`Draft is ${total} characters; the limit is ${max}. Shorten it before sending.`,
        `草稿共 ${total} 个字符，超过上限 ${max}，请删减后再发送。`);
      msg.dataset.tone = 'error';
    } else if (msg.dataset.tone !== 'busy') {
      msg.textContent = '';
      delete msg.dataset.tone;
    }
  };
  // The undo buffer is local to this one editor and expires on the next
  // edit or when the page closes. No persistent draft history is created.
  const clear = root.querySelector('.fb-draft-clear');
  const clearLabel = clear?.innerHTML;
  let cleared = '';
  const edited = () => {
    if (status && !busy && !INSTALL_STATES.has(state) && state !== 'missing') status.textContent = '';
    if (msg) delete msg.dataset.tone;
    if (clear) {
      clear.disabled = busy || (!area.value && !cleared);
      if (cleared) clear.textContent = kit.t('Undo clear', '撤销清空');
      else clear.innerHTML = clearLabel;
    }
    refresh();
  };
  if (clear) clear.disabled = busy || !area.value;
  refresh();
  area.addEventListener('input', () => {
    if (area.readOnly) return;
    cleared = '';
    edited();
  });
  clear?.addEventListener('click', () => {
    if (area.readOnly || clear.disabled) return;
    [area.value, cleared] = [cleared, area.value];
    edited();
    area.focus({ preventScroll: true });
  });
  if (['idle', 'installed', 'uninstalled', 'missing'].includes(state) ||
      (state === 'added' && previousVoiceState !== 'added')) {
    requestAnimationFrame(() => {
      if (!area.isConnected) return;
      area.focus({ preventScroll: true });
      const end = area.value.length;
      try { area.setSelectionRange(end, end); } catch { /* read-only or hidden */ }
      area.scrollTop = area.scrollHeight;
    });
  }
  previousVoiceState = state;
}
