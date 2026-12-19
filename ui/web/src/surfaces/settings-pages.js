// Live page bodies for the production settings window.
//
// The Design Kit builders in ../kit stay byte-for-byte on their artboard sample
// markup (build.mjs regenerates them from design/po-2.4.2). Production installs
// these data-aware wrappers onto the kit instance: with no data they delegate to
// the sample builder, with a view model they render only that data.
//
import { models, shortcuts } from '../additions/model-controls.js';
import { product } from '../product.js';
import { profiles as liveProfiles, privacy, memory as liveMemory } from '../additions/data-controls.js';
import { draftPage } from '../additions/manual-draft.js';
import { failureText } from '../additions/result-data.js';

const SCENARIO_IDS = { development: 'dev', everyday: 'everyday', learning: 'learn', writing: 'write', work: 'work', professional: 'professional' };
const TRIGGER_INDEX = { inline: 0, docked: 1, hybrid: 2, shortcut: 3 };
const THEME_IDS = ['dark', 'light', 'glass'];
const OUTCOMES = ['all', 'verified', 'not_replaced', 'unconfirmed'];
const MASK = '\u2022'.repeat(16);
// Display names as in the baseline (src/ui/qt/design.py PROVIDERS).
const PROVIDER_NAMES = { opencode: 'OpenCode Go', gemini: 'Google Gemini', openai: 'OpenAI', anthropic: 'Anthropic', deepseek: 'DeepSeek' };

const esc = value => String(value ?? '').replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export function installLivePages(PO) {
  const { I, t } = PO;
  const head = (title, desc, actions = '') => `<header class="page-head with-actions"><div><div class="t-title">${title}</div><div class="t-desc">${desc}</div></div><span class="grow"></span>${actions}</header>`;
  const row = (label, desc, ctl, lead = '', extra = '') => `<div class="row ${extra}">${lead ? `<div class="lead">${I(lead)}</div>` : ''}<div class="text"><div class="label">${label}</div>${desc ? `<div class="t-desc">${desc}</div>` : ''}</div><div class="ctl">${ctl}</div></div>`;
  const sect = (title, body, aside = '') => `<section class="section"><div class="section-head"><span class="t-subtitle">${title}</span>${aside ? `<span class="t-desc">${aside}</span>` : ''}</div>${body}</section>`;
  const field = (inner, cls = '', style = 'min-width:220px') => `<div class="field ${cls}" style="${style}">${inner}</div>`;
  const nb = x => `<span class="nb">${x}</span>`;

  // [dot, status text, chip text, chip tone]; text from src/ui_strings.py.
  const missing = ['', t('API key not configured', '未配置 API 密钥'), t('No API key', '未配置密钥'), 'neutral'];
  const providerState = (status) => ({
    stored: ['', t('Key saved · connection untested', '密钥已保存 · 连接未测试'), t('Key saved', '密钥已保存'), 'success'],
    legacy: ['', t('Existing key · connection untested', '已配置旧密钥 · 连接未测试'), t('Key configured', '已配置密钥'), 'success'],
    missing,
    unavailable: ['err', t('Credential store unavailable', '凭据存储不可用'), t('Credential store unavailable', '凭据存储不可用'), 'danger'],
    connection_pending: ['', t('Testing connection…', '正在测试连接……'), t('Testing connection…', '正在测试连接……'), 'cyan'],
    connected: ['ok', t('Metadata accessible · generation unverified', '元数据可访问 · 未验证生成'), t('Metadata accessible', '元数据可访问'), 'success'],
    generation_verified: ['ok', t('Model generation verified', '模型生成已验证'), t('Generation verified', '生成已验证'), 'success'],
    connection_unsupported: ['warn', t('Metadata probe unavailable', '暂无无生成连接探测'), t('Metadata probe unavailable', '暂无无生成连接探测'), 'warning'],
    connection_failed: ['err', t('Connection test failed', '连接测试失败'), t('Connection test failed', '连接测试失败'), 'danger'],
  }[status] || missing);
  const connectionReason = reason => ({
    missing_credential: t('Enter an API key or save one before testing.', '请先输入 API 密钥，或保存后再测试。'),
    invalid_credential: t('Check the key format and remove spaces or line breaks.', '请检查密钥格式，去掉空格和换行。'),
    credential_store: t('Check Windows Credential Manager and confirm the key is accessible.', '请检查 Windows 凭据管理器，确认密钥可读取。'),
    authentication: t('The provider denied access. Check the key and account permissions.', '供应商拒绝访问，请检查密钥和账户权限。'),
    network: t('Could not reach the provider. You can try the test again.', '无法连接供应商，可以手动重新测试。'),
    timeout: t('The provider did not respond in time. You can try the test again.', '供应商响应超时，可以手动重新测试。'),
    rate_limit: t('The provider reported a rate limit. Wait before testing again.', '供应商返回限流，请稍后手动重试。'),
    model_unavailable: t('The model or endpoint is unavailable. Check model access with the provider.', '模型或请求地址不可用，请检查供应商的模型权限。'),
    endpoint_unavailable: t('The old route cannot be verified. Check your saved provider key.', '无法验证旧连接设置，请检查本机已保存的供应商密钥。'),
    invalid_response: t('The response could not verify the test. Check the provider status.', '返回结果无法完成验证，请检查供应商服务状态。'),
    request_parameters: t('The provider rejected the request parameters. Verify the selected provider or model before testing again.', '供应商拒绝了请求参数，请核对所选供应商或模型后手动重试。'),
    provider_service: t('The provider returned a server error. Check its service status before testing again.', '供应商返回了服务端错误，请查看服务状态后手动重试。'),
    local_processing: t('FlowBlown couldn’t complete the test locally. Retry manually or check the local log.', 'FlowBlown 未能在本地完成测试，可手动重试或查看本地日志。'),
    provider: t('The test failed without a specific cause. Check the provider’s service status and account access.', '测试失败，未返回可用的具体原因。请检查供应商服务状态和账户权限。'),
  })[reason] ?? (reason ? failureText(PO, reason) : '');
  const providerName = id => esc(PROVIDER_NAMES[id] ?? id);

  const general = (data) => {
    const cur = data.theme || 'dark';
    const themePick = THEME_IDS.map(th => `
        <div class="theme-quick ${th === cur ? 'on' : ''}" role="radio" aria-checked="${th === cur}">
          ${PO.themeMini(th)}<div class="tq-label">${I(PO.THEMES[th].icon, 's16')}<span>${t(PO.THEMES[th].name, PO.THEMES[th].zh)}</span>${th === cur ? `<span class="check on" style="margin-left:auto">${I('check')}</span>` : ''}</div>
        </div>`).join('');
    const count = Math.max(0, Math.min(5, (Number(data.candidate_count) || 1) - 1));
    const scenario = SCENARIO_IDS[data.scenario] ?? '';
    const trigger = TRIGGER_INDEX[data.trigger_mode];
    return `
      <header class="page-head"><div class="t-title">${t('General', '通用')}</div>
        <div class="t-desc">${t('Core settings and your preferred working mode.', '核心设置与常用工作方式。')}</div></header>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Candidates', '候选')}</span></div>
        <div class="group">
          <div class="row"><div class="text"><div class="label">${t('Candidates per optimization', '每次候选数量')}</div>
            <div class="t-desc">${t('How many candidates each run returns.', '每次优化返回的候选数量。')}</div></div>
            <div class="ctl">${PO.seg(['1', '2', '3', '4', '5', '6'], count, 'num')}</div></div>
          <div class="row"><div class="text"><div class="label">${t('Two variants from the same model', '同一模型生成两条')}</div>
            <div class="t-desc">${t('The same model returns one concise and one detailed version.', '两条候选固定同一模型：一条简略、一条详细。')}</div></div>
            <div class="ctl">${PO.toggle(!!data.same_model)}</div></div>
        </div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Usage scenario', '使用场景')}</span><span class="t-desc">${t('Default optimization style. You can change it anytime.', '默认优化风格，可随时更改。')}</span></div>
        ${PO.scenarios(scenario, { professional: data.professional_mode })}
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Appearance', '外观')}</span><span class="t-desc">${t('More options in Appearance', '更多选项见“外观”')}</span></div>
        <div class="theme-quick-row">${themePick}</div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Trigger', '触发方式')}</span></div>
        <div class="group">
          <div class="row"><div class="lead">${I('hybrid')}</div><div class="text"><div class="label">${t('Floating entry', '悬浮入口')}</div>
            <div class="t-desc">${t('Click in another app’s text field and pause for two seconds. Look for the purple dot beside it or on the right screen edge.', '点进其他应用的输入框，停止输入两秒。紫色圆点会出现在输入框旁或屏幕右侧。')}</div></div>
            <div class="ctl">${PO.seg([t('Beside field', '输入框旁'), t('Docked', '停靠'), `${t('Hybrid', '混合')}<span class="tag">${t('Default', '默认')}</span>`, t('Shortcut only', '仅快捷键')], trigger)}</div></div>
        </div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Draft & voice', '草稿与语音')}</span></div>
        <div class="group">
          ${data.manual_available === true
            ? `<div class="row"><div class="lead">${I('mic')}</div><div class="text"><div class="label">${t('Draft & voice', '草稿与语音')}</div>
            <div class="t-desc">${t('Dictate on this PC, then edit the text before sending.', '在本机转写录音，编辑后再决定是否发送。')}</div></div>
            <div class="ctl"><button type="button" class="btn secondary sm" data-act="settings" data-args='{"page":"draft"}'>${t('Open draft', '打开草稿')}${I('chevron-right')}</button></div></div>`
            : `<div class="row"><div class="lead">${I('mic')}</div><div class="text"><div class="label">${t('Local dictation', '本机录音转写')}</div>
            <div class="t-desc">${t('Finish setup and close any active result to open Draft & voice in the live app.', '在正式入口完成引导，并关闭当前结果后，可从侧栏打开“草稿与语音”。')}</div></div></div>`}
        </div>
      </section>
      ${data.build ? `<details class="section po-about">
        <summary class="t-subtitle">${t('About', '关于')} <span>${esc(product.name)}</span> ${esc(product.version)}</summary>
        <div class="group">${row(esc(data.build),
          t('Templates and comparison are in Prompt Profiles. Engineering assistance is off each time you start.',
            '可在“提示档案”中使用模板和对比工具。每次启动时工业辅助默认关闭。'),
          '', 'sparkle-solo')}</div>
      </details>` : ''}`;
  };

  const appearance = (data) => {
    const cur = data.theme || 'dark';
    const shown = document.documentElement.dataset;
    const glass = shown.transparency === 'on' && shown.theme === 'glass' && shown.contrast !== 'high';
    const reason = shown.transparencyReason;
    const appEnabled = shown.transparencyRequested !== 'off';
    const desc = {
      dark: t('Midnight navy, focused for long sessions.', '午夜海军蓝，适合长时间专注使用。'),
      light: t('Cool white surfaces with strong contrast.', '冷白表面，对比清晰。'),
      glass: t('Frosted background, darker reading area.', '透出柔和的背景色，正文区域加深。'),
    };
    const cards = THEME_IDS.map(th => `
        <div class="theme-card ${th === cur ? 'on' : ''}" role="radio" aria-checked="${th === cur}">
          ${PO.themeMini(th)}
          <div class="tc-foot"><span class="radio ${th === cur ? 'on' : ''}"></span>
            <div><div class="label">${t(PO.THEMES[th].name, PO.THEMES[th].zh)} ${th === 'glass' && cur === 'glass'
                ? PO.chip(glass ? t('Translucent', '已透景') : t('Opaque', '不透明'), glass ? 'accent' : 'neutral') : ''}</div>
            <div class="t-caption" style="margin-top:2px">${desc[th]}</div></div></div>
        </div>`).join('');
    const fallback = {
      app_disabled: t('Transparency is off in FlowBlown. Glass is using a solid background.', 'FlowBlown 应用内透明已关闭，当前使用不透明底色。'),
      windows_disabled: t('Windows transparency effects are off. Glass is using a solid background.', 'Windows 的透明效果已关闭，当前使用不透明底色。'),
      high_contrast: t('High contrast is on. Glass is using a solid background for readability.', '高对比度已开启，当前使用不透明底色。'),
      system_restricted: t('Transparency is unavailable in the current Windows environment. Glass is using a solid background.', '当前 Windows 环境无法启用透明效果，已使用不透明底色。'),
      render_failed: t('This window could not render transparency. Glass is using a solid background.', '当前窗口未能渲染透明效果，已使用不透明底色。'),
      offscreen: t('Transparency is unavailable in this window.', '此窗口无法使用透明效果。'),
    };
    const glassNote = cur !== 'glass'
      ? t('Dark and Light use a solid background.', '深色与浅色使用不透明底色。')
      : glass
        ? t('Windows is blurring the background behind this window. Text and icons stay sharp.', 'Windows 正在模糊窗口背后的画面，文字与图标保持清晰。')
        : fallback[reason] ?? t('This window is using a solid background.', '当前窗口使用不透明底色。');
    const windowsDisabled = cur === 'glass' && reason === 'windows_disabled';
    return `
      <header class="page-head"><div class="t-title">${t('Appearance', '外观')}</div>
        <div class="t-desc">${t('Applies to settings, results, the dot and the capsule. Switches instantly.', '应用于设置、结果、圆点与胶囊，切换即时生效。')}</div></header>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Theme', '主题')}</span></div>
        <div class="theme-cards" role="radiogroup">${cards}</div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Preview', '预览')}</span><span class="t-desc">${t('How floating controls look over other apps', '悬浮控件在其他应用上的效果')}</span></div>
        <div class="preview-stage">
          <div class="ps-host"><div class="ps-line" style="width:72%"></div><div class="ps-line" style="width:58%"></div>
            <div class="ps-text">${t('Summarize this thread and list next steps', '总结这个讨论并列出后续步骤')}<span class="ps-caret"></span></div></div>
          ${PO.dot({ style: 'left:404px; top:96px' })}
          ${PO.dock({ style: 'right:0; top:30px' })}
          <span class="ps-cap" style="left:396px; top:134px">${t('Inline Dot', '行内圆点')}</span>
          <div class="ps-row"><span class="ps-gap"></span><div class="ps-group">${PO.capsule()}<span class="ps-cap">${t('Capsule — after a click', '胶囊 — 点击后')}</span></div></div>
          <span class="ps-cap" style="right:8px; top:76px">${t('Docked Dot', '停靠圆点')}</span>
        </div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Transparency', '透明效果')}</span></div>
        <div class="notice">${I('info')}<div>
          <div role="status" tabindex="-1" data-glass-control="status">${glassNote}</div>
          ${windowsDisabled ? `<div class="t-desc">${t('Settings → Personalization → Colors → Transparency effects', '设置 → 个性化 → 颜色 → 透明效果')}</div>
            <div class="po-windows-colors-error" role="alert" hidden>${t('Could not open Windows Colors. Use the path above.', '无法打开 Windows 颜色设置，请按上方路径手动打开。')}</div>` : ''}
          ${cur === 'glass' ? `<div class="po-glass-actions">
            ${windowsDisabled ? `<button type="button" class="btn primary sm" data-glass-control="windows-colors" data-shell-appearance="open_windows_colors">${t('Open Windows Colors', '打开 Windows 颜色设置')}</button>` : ''}
            ${appEnabled ? `<button type="button" class="btn secondary sm" data-glass-control="refresh" data-shell-appearance="refresh">${t('Check again', '重新检测')}</button>` : ''}
            <button type="button" class="btn secondary sm" role="switch" aria-checked="${appEnabled}"
              aria-label="${t('Transparency in FlowBlown', 'FlowBlown 应用内透明')}" data-glass-control="toggle"
              data-act="set_preference" data-args='{"name":"transparency","value":${!appEnabled}}'>${appEnabled
                ? t('Turn off in FlowBlown', '关闭应用内透明') : t('Turn on in FlowBlown', '开启应用内透明')}</button>
          </div>` : ''}
        </div></div>
      </section>`;
  };

  const connection = p => {
    if (p.offline) return ['', t('Local demo · no network', '本地演示 · 不联网'), t('Offline demo', '离线演示'), 'neutral'];
    if (!p.trial) return providerState(p.status);
    const [dot, status, , tone] = providerState(p.trial === 'pending' ? 'connection_pending' : p.trial);
    return [dot, t(`Unsaved key test · ${status}`, `未保存密钥的测试 · ${status}`), t('Unsaved key', '新密钥未保存'), tone];
  };
  const keyFeedback = action => ({
    saved: t('Key saved on this PC. You can now test the connection.', '密钥已保存在本机，可继续测试连接。'),
    deleted: t('Saved key deleted.', '已删除保存的密钥。'),
    invalid: t('Check the key format. No spaces or line breaks.', '请检查密钥格式，不能包含空格或换行。'),
    save_failed: t('Could not confirm the save. Check Windows Credential Manager and retry.', '无法确认保存成功。请检查 Windows 凭据管理器后重试。'),
    delete_failed: t('Could not confirm deletion. Check Windows Credential Manager.', '未能确认删除结果，请检查 Windows 凭据管理器。'),
    saved_untracked: t('The key is stored, but its local settings could not be updated.', '密钥已存入凭据管理器，但未能更新本地设置。'),
    deleted_untracked: t('The key was removed, but its local settings could not be updated.', '密钥已移除，但未能更新本地设置。'),
  })[action] ?? '';
  const providers = (data) => {
    const P = data.providers || [];
    const catalog = data.catalog || [];
    const slots = data.slots || [];
    const shortcuts = data.shortcuts || {};
    const shortcutStates = data.shortcut_states || {};
    const liveShortcut = shortcutStates.optimize === 'active' && shortcuts.optimize ? shortcuts.optimize : '';
    const slotProvider = slot => catalog.find(m => m.id === slot.model)?.provider ?? String(slot.model ?? '').split(':')[0];
    const routes = slots.flatMap((slot, i) => {
      const route = catalog.find(m => m.id === slot.model);
      return route ? [{ ...route, slot: i + 1 }] : [];
    });
    const summary = routes.length ? t('On demand · Current destination', '按需联网 · 当前模型') + ' · ' + routes.map(route =>
      providerName(route.provider) + ' / ' + esc(route.title)).join(' · ') : '';
    const list = `<div class="list">${P.map((p, i) => {
      const [dot, text] = connection(p);
      return `<div class="li ${i === 0 ? 'on' : ''}"><div class="avatar">${providerName(p.name)[0] ?? '?'}</div><div class="grow"><div class="ttl">${providerName(p.name)}</div><div class="sub ${dot === 'err' ? 'err' : ''}"><span class="sdot ${dot}"></span>${text}</div></div>${I('chevron-right', 's16')}</div>`;
    }).join('')}</div>`;
    const blocks = P.map(p => {
      const [dot, text] = connection(p);
      const [, , chipText, tone] = p.offline ? connection(p) : providerState(
        p.status === 'unavailable' ? 'unavailable' : p.key_stored ? 'stored' : 'missing');
      const name = esc(p.name);
      const id = `provider-${esc(p.name)}`;
      const placeholder = p.offline ? t('Disabled in offline demo', '离线演示不使用密钥') : p.key_stored
        ? t('Enter a new key to replace the saved one', '如需更换，请在此输入新密钥')
        : t('Paste your API key here', '在此粘贴 API 密钥');
      const current = routes.filter(route => route.provider === p.name);
      const go = p.name === 'opencode';
      const testModels = go && !p.offline ? catalog.filter(route => route.provider === p.name) : [];
      const initialModel = current[0]?.id ?? testModels[0]?.id;
      const tested = p.tested_model && catalog.find(route => route.id === p.tested_model);
      const feedback = keyFeedback(p.key_action);
      const reason = go && p.reason === 'missing_credential'
        ? t('Save an OpenCode Go key before testing this model.', '请先保存 OpenCode Go 密钥，再验证模型。')
        : connectionReason(p.reason);
      const testHint = p.offline ? '' : go
        ? t('Go has no metadata test. Model verification uses the saved key and needs confirmation. A charge may apply.', 'Go 暂无元数据测试。模型验证使用已保存的密钥，须另行确认，可能收费。')
        : t('Checks provider model metadata using the entered key, or the saved key if the field is empty.', '检查供应商模型元数据。优先使用输入的密钥，留空则使用已保存的密钥。');
      const toneClass = ['saved', 'deleted'].includes(p.key_action) ? 'ok' : 'err';
      const failedKeyAction = ['invalid', 'save_failed', 'saved_untracked', 'delete_failed', 'deleted_untracked'].includes(p.key_action);
      let next = '';
      if (!p.offline && p.key_stored && !data.return_to && !failedKeyAction) {
        const assigned = slots.some(slot => slotProvider(slot) === p.name);
        const keysReady = slots.every(slot => slotProvider(slot) === p.name || catalog.find(m => m.id === slot.model)?.configured === true);
        if (!assigned) {
          next = `<span class="prov-next-note">${t('This provider is not assigned to a slot yet. Choose it in Models.', '该供应商尚未用于当前槽位，请在“模型”中选择。')}</span>
            <button type="button" class="link prov-next-pick">${t('Choose in Models', '在“模型”中选择')}${I('chevron-right')}</button>`;
        } else if (keysReady && liveShortcut) {
          next = `<span class="prov-next-note">${t(`Select text in an input box, then press <span class="kbd">${esc(liveShortcut)}</span>.`,
            `到输入框选中文字，按 <span class="kbd">${esc(liveShortcut)}</span>。`)}</span>
            <button type="button" class="btn primary sm prov-done">${data.manual_available === true
              ? t('Write a draft', '写草稿') : t('Done', '完成')}</button>`;
        } else if (keysReady) {
          next = `<span class="prov-next-note">${t('No optimize shortcut is registered. Open Shortcuts settings.', '尚未注册优化快捷键，请前往快捷键设置。')}</span>
            <button type="button" class="link prov-next-shortcuts">${t('Shortcuts settings', '快捷键设置')}${I('chevron-right')}</button>`;
        } else {
          next = `<span class="prov-next-note">${t('Save keys for providers used by the other enabled slots before finishing.', '其他启用槽位还缺少密钥，请先为对应供应商保存密钥。')}</span>`;
        }
      }
      return `<div class="provider" data-provider="${name}">
        <div class="detail-head"><div class="avatar" style="width:40px;height:40px;border-radius:10px;display:grid;place-items:center;background:var(--neutral-soft);font-weight:600">${providerName(p.name)[0] ?? '?'}</div><div class="t-subtitle">${providerName(p.name)}</div><span class="grow"></span>${PO.chip(chipText, tone, tone === 'success' ? 'check' : '')}</div>
        <div style="padding:16px 18px; display:flex; flex-direction:column; gap:14px">
          <div><div class="field-label">${t('API key', 'API 密钥')}<span>${p.offline ? t('Open FlowBlown.exe to save keys', '请用 FlowBlown.exe 保存密钥') : t('Encrypted on this PC', '加密保存在此电脑')}</span></div>
            ${p.key_stored ? `<div class="po-stored"><span class="secret">${MASK}</span> ${t('Saved', '已保存')}</div>` : ''}
            <label class="field wide po-key-entry" for="${id}">${I('lock')}<input class="prov-key" id="${id}" type="password" maxlength="8192" autocomplete="new-password" spellcheck="false" aria-label="${t('API key', 'API 密钥')}" placeholder="${placeholder}" aria-describedby="${id}-note"></label>
            <div class="field-msg po-key-note ${toneClass}" id="${id}-note" role="status" aria-live="polite" ${feedback ? '' : 'hidden'}>${feedback}</div>
          </div>
          <div class="kv prov-details">
            <span>${t('Connection', '连接')}</span><div class="prov-check">
              <div class="prov-test-result" role="status" data-status="${esc(p.trial || p.status)}" data-reason="${esc(p.reason)}">
                <div class="field-msg ${dot}" style="margin:0">${I(dot === 'ok' ? 'check' : dot === 'warn' || dot === 'err' ? 'warning' : 'info')}${text}</div>
                ${p.tested_model ? `<div class="t-caption">${t('Model tested', '测试模型')} · ${esc(tested?.title ?? p.tested_model)}</div>` : ''}
                ${reason ? `<div class="t-caption">${reason}</div>` : ''}
              </div>
              ${testHint ? `<div class="t-caption" id="${id}-test-note">${testHint}</div>` : ''}
              ${testModels.length ? `<label class="t-caption" for="${id}-test-model">${t('Model to verify', '待验证模型')}</label>
                <select class="field prov-test-model" id="${id}-test-model">${testModels.map(route =>
                  `<option value="${esc(route.id)}"${route.id === initialModel ? ' selected' : ''}>${esc(route.title)}</option>`).join('')}</select>` : ''}
              <button class="btn secondary sm prov-test" ${testHint ? `aria-describedby="${id}-test-note"` : ''}>${I('refresh')}${t('Test connection', '测试连接')}</button>
            </div>
            <span>${t('Models', '模型')}</span><div class="prov-check">
              <div class="prov-slot-models">${current.length ? current.map(route =>
                `<div>${t('Slot', '槽位')} ${route.slot} · ${esc(route.title)}</div>`).join('') : t('No current slots', '当前没有候选槽使用此供应商')}</div>
              <button class="link prov-models">${t('Choose in Models', '在“模型”中选择')}${I('chevron-right')}</button>
            </div>
          </div>
        </div>
        <div class="prov-actions" style="display:flex; align-items:center; gap:8px; padding:12px 18px"><button class="btn primary sm prov-save">${t('Save key', '保存密钥')}</button>${p.key_stored ? `<button class="btn danger-ghost sm prov-delete">${I('trash')}${t('Delete key', '删除密钥')}</button>` : ''}${next ? `<div class="prov-next">${next}</div>` : ''}</div>
      </div>`;
    }).join('');
    return head(t('Providers', '供应商'), summary
      ? summary + ' · ' + t('One request per candidate. Provider charges may apply.', '每个候选分别请求一次，供应商可能收费。')
      : t('Connect providers with your own API keys. Keys stay on this PC and are never displayed after saving.', '使用你自己的 API 密钥连接供应商。密钥保存在本机，保存后不再显示。'), '') +
      `<div class="split" style="margin-top:4px">${list}<div class="detail">${blocks}</div></div>`;
  };

  const profiles = (data) => {
    const L = data.profiles || [];
    const list = `<div class="list">${L.map((p, i) => `<div class="li ${p.active ? 'on' : i === 0 ? 'on' : ''}" data-profile-id="${esc(p.id)}"><div class="avatar">${I('profiles', 's18')}</div><div class="grow"><div class="ttl">${esc(p.name)}</div><div class="sub">${p.active ? `<span class="sdot ok"></span>${t('Active', '启用中')} · ` : ''}${esc(p.description)}</div></div></div>`).join('')}</div>`;
    const active = L.find(p => p.active) || L[0];
    const detail = active ? `<div class="detail">
        <div class="detail-head"><div><div class="t-subtitle">${esc(active.name)}</div><div class="t-caption">${t('Added to every optimization while active', '启用时附加到每次优化')}</div></div><span class="grow"></span><span class="toggle-wrap">${t('Active', '启用')}${PO.toggle(!!active.active)}</span></div>
        <div style="padding:16px 18px; display:flex; flex-direction:column; gap:14px">
          <div><div class="field-label">${t('Name', '名称')}</div>${field(esc(active.name), 'wide', '')}</div>
          <div><div class="field-label">${t('Description', '说明')}</div>${field(esc(active.description), 'wide', '')}</div>
        </div>
      </div>` : '';
    const styles = data.style_entries || [];
    const styleSection = sect(t('Personal Style', '个人表达偏好'), `<div class="group">
        ${styles.map(value => `<div class="row"><div class="text"><div class="label" style="white-space:normal">${esc(value)}</div></div></div>`).join('')}
        <div class="row"><div class="text"><div class="label">${t('Remember this preference', '记住这条表达偏好')}</div></div><div class="ctl">${field(`<input class="style-input" type="text" autocomplete="off" style="flex:1;min-width:0;border:0;background:transparent;color:inherit;font:inherit;outline:none" aria-label="${t('Remember this preference', '记住这条表达偏好')}">`, '', 'min-width:260px')}<button class="btn secondary sm style-remember">${t('Save', '保存')}</button></div></div>
      </div>`);
    return head(t('Prompt Profiles', '提示档案'), t('Reusable project instructions added to your prompts while a profile is active.', '可复用的项目指令，启用档案时会附加到你的提示词中。'), '') + `<div class="split" style="margin-top:4px">${list}${detail}</div>` + styleSection;
  };

  const language = (data) => {
    const index = data.system_language ? 0 : data.language === 'zh' ? 2 : 1;
    return head(t('Language', '语言'), t('Choose the language of the app controls.', '选择应用界面的显示语言。')) +
      sect(t('Interface', '界面'), `<div class="group">${row(t('Display language', '显示语言'), t('System follows the Windows display language.', '“跟随系统”使用 Windows 显示语言。'), PO.seg([t('System', '跟随系统'), 'English', '简体中文'], index), 'language')}</div>`) +
      sect(t('Preview', '预览'), `<div class="cmp">
        <div class="pane"><div class="pane-head">English</div><div class="pane-body" style="display:flex; flex-direction:column; gap:10px; align-items:flex-start">${PO.capsule().replace('优化</button>', 'Optimize</button>')}<span class="tip po-language-tip" style="position:relative">Click to open ${esc(product.name)}</span></div></div>
        <div class="pane"><div class="pane-head">简体中文</div><div class="pane-body" style="display:flex; flex-direction:column; gap:10px; align-items:flex-start">${PO.capsule().replace('Optimize</button>', '优化</button>')}<span class="tip po-language-tip" style="position:relative">点击打开 ${esc(product.name)}</span></div></div>
      </div>`);
  };

  const memory = (tab, data) => {
    const prefs = data.preferences || [];
    const evidence = prefs.reduce((total, item) => total + (Number(item.evidence_count) || 0), 0);
    const consented = !!data.consented;
    const strip = `<div class="group"><div class="stats">
        <div><div class="lbl">${t('Learning', '学习状态')}</div><div style="display:flex; gap:6px; margin-top:6px; flex-wrap:wrap">${PO.chip(t('Local: on', '本地：开启'), 'success', 'check')}${consented ? PO.chip(t('Cloud learning authorized', '云端学习已授权'), 'success', 'check') : PO.chip(t('Cloud: authorization required', '云端：需要授权'), 'warning')}</div></div>
        <div><div class="num">${prefs.length}</div><div class="lbl">${t('Preferences', '偏好')}</div></div>
        <div><div class="num">${evidence}</div><div class="lbl">${t('Evidence events', '证据事件')}</div></div>
      </div></div>`;
    const tabs = `<div class="tabs" style="margin-top:22px"><span class="${tab === 'prefs' ? 'on' : ''}">${t('Learned preferences', '已学习偏好')}<span class="count">${prefs.length}</span></span><span class="${tab === 'examples' ? 'on' : ''}">${t('Personal examples', '个人示例')}</span></div>`;
    const body = tab === 'prefs'
      ? `<div class="split" style="grid-template-columns: 300px 1fr"><div class="list">${prefs.map((p, i) => `<div class="li ${i === 0 ? 'on' : ''}" style="align-items:flex-start"><div class="grow"><div class="ttl" style="white-space:normal">${esc(p.title)}</div><div class="sub" style="margin-top:4px">${t(`${p.evidence_count} edits`, `${p.evidence_count} 次修改`)}</div></div></div>`).join('')}</div></div>`
      : '<div class="group"></div>';
    return head(t('Memory Center', '记忆中心'), t('What you taught the app through edits, with evidence for each item.', '从你的修改中学到的内容，以及每项背后的证据。'), '') + strip + tabs + body;
  };

  const history = (data) => {
    const oc = {
      verified: PO.chip(t('Verified', '已验证'), 'success', 'check'),
      not_replaced: PO.chip(t('Not replaced', '未替换'), 'warning', 'warning'),
      unconfirmed: PO.chip(t('Unconfirmed', '未确认'), 'cyan', 'info'),
    };
    const rows = data.history || [];
    const verified = rows.filter(item => item.outcome === 'verified').length;
    const total = rows.length;
    const filterIndex = OUTCOMES.indexOf(data.history_filter || 'all');
    const items = rows.map(item => `<div class="hist-item"><div class="hist-meta"><span class="t-caption nb">${esc(item.date || item.app)}</span><span class="grow"></span>${oc[item.outcome] || ''}${item.date !== undefined ? `<button class="btn danger-ghost sm" data-act="history_delete" data-args="${esc(JSON.stringify({id:item.id}))}">${t('Delete','删除')}</button>` : ''}</div><div class="t-desc" style="overflow-wrap:anywhere">${esc(item.preview)}</div></div>`).join('');
    return head(t('History & Advanced', '历史与高级'), t('Local history, troubleshooting and compatibility. Everything here stays on this PC.', '本地历史、故障排查与兼容性选项。此处所有内容都只保存在本机。')) +
      sect(t('History', '历史'), `<div class="group">
        <div class="row" data-live="history_enabled"><div class="lead">${I('history')}</div><div class="text"><div class="label">${t('Keep history', '保留历史')}</div><div class="t-desc">${t('History saves only results checked after a replacement attempt. Copying alone adds no record. You can reopen the last result for 10 minutes even with history off.', '本地历史只保存尝试替换后经过检查的结果。仅复制不会添加记录。即使关闭历史，仍可在 10 分钟内重新打开上次结果。')}</div></div><div class="ctl">${PO.toggle(!!data.history_enabled)}</div></div>
      </div>
      <div class="group hist" style="margin-top:12px">
        <div class="hist-bar">${PO.seg([t('All', '全部'), t('Verified', '已验证'), t('Not replaced', '未替换'), t('Unconfirmed', '未确认')], filterIndex)}<span class="grow"></span></div>
        ${items}
        ${data.build && items ? `<button class="btn danger-ghost sm" data-act="history_clear">${t('Clear listed records','清除所列记录')}</button>` : ''}
        <div class="hist-foot">${I('info', 's14')}<span class="grow">${t(`Only Verified replacements count as success. ${nb(`${verified} of ${total}`)}. Not replaced and Unconfirmed are not counted.`, `只有已验证的替换计为成功。${nb(`${total} 次中 ${verified} 次`)}。未替换和未确认不计入成功。`)}</span></div>
      </div>`) +
      sect(t('Compatibility', '兼容性'), `<div class="group">
        <div class="row" data-live="legacy_trigger"><div class="lead">${I('dock-edge')}</div><div class="text"><div class="label">${t('Legacy edge capsule', '旧版边缘胶囊')}</div><div class="t-desc">${t('Show the Optimize capsule directly at the field edge. Floating entry in General is then unavailable.', '直接在输入框边缘显示优化胶囊。开启后，“通用”中的悬浮入口不可用。')}</div></div><div class="ctl">${PO.toggle(data.trigger_mode === 'legacy')}</div></div>
        <div class="row" data-live="chip_hover_only"><div class="lead">${I('eye-off')}</div><div class="text"><div class="label">${t('Show only on hover', '仅悬停时显示')}</div><div class="t-desc">${t('Applies to the legacy edge capsule.', '仅用于旧版边缘胶囊。')}</div></div><div class="ctl">${PO.toggle(!!data.chip_hover_only)}</div></div>
      </div>`);
  };

  const builders = { general, appearance, providers, language, history,
    profiles: data => data.style_enabled === undefined ? profiles(data) : liveProfiles(PO, data),
    models: data => data.catalog ? models(PO, data) : '',
    shortcuts: data => data.shortcuts ? shortcuts(PO, data) : '',
    privacy: data => privacy(PO, data),
    draft: data => draftPage(PO, data),
  };
  for (const [name, builder] of Object.entries(builders)) {
    const sample = PO.pages[name];
    PO.pages[name] = (data) => (data ? builder(data) : sample ? sample.call(PO, data) : '');
  }
  const sampleMemory = PO.pages.memory;
  PO.pages.memory = (tab, data) => (data ? (data.build ? liveMemory(PO, data) : memory(tab, data)) : sampleMemory.call(PO, tab));
}
