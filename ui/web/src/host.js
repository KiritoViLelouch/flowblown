import { renderSurface, surfaceKeys } from './surfaces/index.js';
import { product } from './product.js';
import { listenForBinding } from './additions/shortcut-controls.js';
import { mountPromptTools } from './additions/prompt-tools.js';
import { mountEntry } from './additions/entry.js';
import { toggleModelMenu } from './additions/result-data.js';
import { revealReviewFeedback, revealReviewVoice } from './additions/candidate-voice.js';
import { listenForCandidateGesture } from './additions/candidate-gesture.js';
import { impressionRows } from './additions/data-controls.js';
import { observeAppearancePreview } from './surfaces/appearance-preview.js';

const root = document.querySelector('#surface');
const appearance = document.documentElement;
const webview = globalThis.chrome?.webview;
const forcedColors = matchMedia('(forced-colors: active)');
const versionActions = new Set(['copy', 'replace', 'refine', 'commit_edit']);
let surface;
let lang = 'en';
let theme = 'dark';
let preferences = {};
let stopAppearancePreview;
let undoTimer;
let navigation;

// Switching into or out of memory rotates the logical surface ID. Keep only
// the last page requested while its predecessor is awaiting a new address.
// Never replay form controls, permissions, keyboard input or other intents.
function cancelNavigation() {
  clearTimeout(navigation?.timer);
  navigation = undefined;
}

function navigate(page) {
  if (navigation) {
    navigation.last = page;
    return;
  }
  // A modal confirmation can prevent the transition. Drop a stale request
  // instead of replaying it when an unrelated window later opens.
  navigation = { sent: page, last: page, timer: setTimeout(cancelNavigation, 1500) };
  intent('settings', { page });
}

function pageReceived() {
  if (!navigation || surface.model.page !== navigation.sent) return;
  const { sent, last } = navigation;
  cancelNavigation();
  if (last !== sent) navigate(last);
}

function showExpiry() {
  clearTimeout(undoTimer);
  const label = root.querySelector('[data-undo-t]');
  if (!label || !surface?.model.undo_token) return;
  const left = Math.max(0, Math.ceil((surface.expires - performance.now()) / 1000));
  // Keep the kit's compact unit at every tick so a locale change cannot
  // widen the measured toast after it is placed. Localize the spoken label.
  label.textContent = `${left} s`;
  label.setAttribute('aria-label', lang === 'zh' ? `${left} 秒` : `${left} seconds`);
  if (left) undoTimer = setTimeout(showExpiry, 250);
  else root.querySelector('[data-act="undo"]')?.setAttribute('disabled', '');
}

function mount(next, fresh) {
  const win = root.firstElementChild;
  const page = next?.firstElementChild;
  if (page?.matches('.fb-entry')) {
    mountEntry(root, next);
    return;
  }
  if (win?.matches('.win.po-live') && page?.matches('.win.po-live') &&
      win.dataset.uiLanguage === lang && win.querySelector('.sidebar') && page.querySelector('.sidebar')) {
    // Navigation must not reattach the host, rebuild the title bar or lose sidebar focus.
    const selected = page.querySelector('.nav-item.active')?.dataset.nav;
    const oldSidebar = win.querySelector('.sidebar');
    const newSidebar = page.querySelector('.sidebar');
    const oldDraft = oldSidebar?.querySelector('[data-nav="draft"]');
    const newDraft = newSidebar?.querySelector('[data-nav="draft"]');
    if (newDraft && !oldDraft) {
      const first = oldSidebar.querySelector('[data-nav]:not([data-nav="tutorial"]), .nav-label');
      oldSidebar.insertBefore(newDraft, first ?? oldSidebar.querySelector('.grow'));
    } else if (!newDraft && oldDraft) oldDraft.remove();
    if (newSidebar && !newSidebar.querySelector('[data-nav="voice"]')) oldSidebar?.querySelector('[data-nav="voice"]')?.remove();
    for (const item of win.querySelectorAll('.sidebar [data-nav]')) {
      if (item.dataset.act === 'tutorial') continue;
      const active = item.dataset.nav === selected;
      item.classList.toggle('active', active);
      item.setAttribute('aria-selected', String(active));
    }
    win.querySelector('main.content').replaceChildren(...page.querySelector('main.content').childNodes);
    if (fresh) window.dispatchEvent(new Event('po-plate-ready'));
  } else {
    if (page?.matches('.win.po-live')) page.dataset.uiLanguage = lang;
    root.replaceChildren(...(next ? [next] : []));
  }
}

// Measure a lone answer once, after insertion but before the first layout report.
// Keep that height through tab changes and stream patches. A manual resize always
// wins through the host's po-sized client dimensions.
function sizeReview() {
  if (surface?.type !== 'review' || appearance.classList.contains('po-sized')) return;
  const panel = root.querySelector('.rwin.po-live:not(.fb-continuation)');
  if (!panel) return;
  if (surface.reviewHeight === undefined) {
    const full = panel.offsetHeight;
    if (!full) return;
    surface.reviewHeight = full;
    if (surface.model.candidates.length === 1) {
      panel.style.height = 'max-content';
      // Reserve space for the model, detail and adjustment controls on the
      // Refine tab. Deliberate resizing can still go down to 510 DIP.
      surface.reviewHeight = Math.min(full, Math.max(552, panel.offsetHeight));
    }
  }
  panel.style.height = `${surface.reviewHeight}px`;
}

function render(fresh = false) {
  const scroll = root.querySelector('.content-scroll');
  const impressionStage = root.querySelector('[data-portrait-import]')?.dataset.portraitImport;
  const stageChanged = impressionStage !== surface?.model.portrait_import?.stage;
  const top = !stageChanged && scroll?.dataset.page === surface?.model.page ? scroll?.scrollTop : 0;
  const oldId = root.firstElementChild?.dataset.surface;
  const resultList = oldId === surface?.id && surface?.type === 'result'
    ? root.querySelector('.result .cands') : null;
  const resultScroll = resultList?.scrollTop ?? 0;
  const oldSelected = resultList?.querySelector('.cand.on[data-cand]');
  const oldSelectedTop = oldSelected?.getBoundingClientRect().top;
  const oldBounds = resultList?.getBoundingClientRect();
  const selectedWasVisible = oldSelected && oldSelectedTop >= oldBounds.top && oldSelectedTop < oldBounds.bottom;
  const focusedGlassControl = oldId === surface?.id
    ? document.activeElement?.dataset?.glassControl : undefined;
  const tools = surface?.type === 'settings' && surface.model.page === 'profiles'
    ? surface.model.values?.prompt_tools : null;
  const oldTools = tools && oldId === surface?.id ? root.querySelector('.fb-tools')?.localPromptState : null;
  // An asset acknowledgment must not erase unrelated, unsaved profile edits.
  const unsaved = oldTools && tools.action && tools.serial !== oldTools.serial
    ? [...root.querySelectorAll('[data-profile-draft]')] : [];
  // Keep each unsaved password in its own input when a diagnostic selects another provider.
  // Passwords never move to view state, storage, attributes or an outgoing patch.
  const providerUpdate = oldId === surface?.id && surface?.model.page === 'providers';
  const passwords = providerUpdate ? [...root.querySelectorAll('.provider .prov-key')].filter(input => {
    const next = surface.model.providers?.find(item => item.name === input.closest('.provider').dataset.provider);
    const acknowledged = input.readOnly && ['saved', 'saved_untracked'].includes(next?.key_action);
    return next && !next.offline && !acknowledged;
  }) : [];
  const oldTestModel = providerUpdate ? root.querySelector('.prov-test-model') : null;
  const editable = '#feedback, #revision, .po-options select[name="depth"]';
  const previousFeedback = oldId === surface?.id ? root.querySelector('#feedback') : null;
  const voiceEdit = surface?.model.candidate_voice;
  const reviewScroll = previousFeedback?.closest('.main')?.scrollTop;
  const oldVoiceState = previousFeedback && root.querySelector('.fb-candidate-voice-status')?.dataset.state;
  const activeCard = surface?.model.candidates?.[surface.model.sel ?? 0];
  const revision = activeCard?.candidate_token ?? activeCard?.version;
  const fields = oldId === surface?.id ? [...root.querySelectorAll(editable)] : [];
  const outgoing = fields.find(el => el.name === 'feedback');
  if (outgoing) {
    surface.reviewDrafts ??= new Map();
    surface.reviewDrafts.set(outgoing.dataset.candidate, { version: outgoing.dataset.version,
      voiceEdit: outgoing.dataset.voiceEdit, values: Object.fromEntries(fields.filter(el => el.name).map(el => [el.name, el.value])) });
  }
  const saved = surface?.reviewDrafts?.get(String(surface?.model.sel));
  const drafts = fields.filter(el => el.dataset.candidate === String(surface?.model.sel)
    && el.dataset.version === String(revision));
  const focused = drafts.find(el => el === document.activeElement);
  const focusedModel = oldId === surface?.id && document.activeElement?.matches('[data-next-model-choice]')
    && JSON.parse(document.activeElement.dataset.args).candidate_token === revision;
  const openModelMenu = oldId === surface?.id ? root.querySelector('[data-next-model-menu]:not([hidden])') : null;
  // A same-page refresh (for instance, restoring settings) may carry the
  // last acknowledged value. Never overwrite live typing with that snapshot.
  // A recording or a manual send locks the old field before it posts, so
  // their acknowledged text and newly appended transcript always win.
  const typedDraft = oldId === surface?.id && surface?.type === 'settings' && surface.model.page === 'draft'
    ? root.querySelector('#fb-draft:not([readonly])') : null;
  const continuationDraft = oldId === surface?.id ? root.querySelector('#continuation-prefix') : null;
  const continuationFocused = continuationDraft && continuationDraft === document.activeElement;
  stopAppearancePreview?.();
  mount(surface && renderSurface(surface.type, surface.model, theme, lang), fresh);
  sizeReview();
  // Localize the desktop's accessible names. Leave the reusable design builders
  // and all user-authored text (including prompts mentioning PO) unchanged.
  for (const control of root.querySelectorAll('.capsule[aria-label], .dot[aria-label], .dock[aria-label]')) {
    const label = control.getAttribute('aria-label');
    if (['Open Prompt Optimizer', '打开 Prompt Optimizer', 'Prompt Optimizer'].includes(label)) {
      control.setAttribute('aria-label', label.replace('Prompt Optimizer', product.name));
    }
  }
  if (root.firstElementChild) root.firstElementChild.dataset.surface = surface.id;
  showCandidateCopyHint();
  if (tools) mountPromptTools(root, tools, lang, intent, oldTools);
  for (const form of unsaved) {
    const match = root.querySelector('[data-profile-draft="' + CSS.escape(form.dataset.profileDraft) + '"]');
    if (!match) continue;
    const parent = match.closest('details');
    if (parent) parent.open = form.closest('details')?.open ?? false;
    match.replaceWith(form);
  }
  showExpiry();
  // Only interactive window surfaces get keyboard stops. Passive plates never take focus.
  if (['settings', 'memory', 'onboarding', 'review', 'prediction'].includes(surface?.type)) {
    for (const control of root.querySelectorAll('[data-act], [role="button"], .onb-try .cap-peek')) {
      if (control.matches('button,input,select,textarea,a[href]') ||
          control.closest('[aria-disabled="true"],.disabled')) continue;
      control.tabIndex = 0;
      if (!control.hasAttribute('role')) control.setAttribute('role', 'button');
    }
  }
  for (const field of root.querySelectorAll(editable)) {
    field.dataset.candidate = surface.model.sel;
    field.dataset.version = revision;
    const draft = drafts.find(el => el.id === field.id && el.name === field.name);
    const value = draft?.value ?? (saved?.version === String(revision) ? saved.values[field.name] : undefined);
    if (value !== undefined && (!field.options || [...field.options].some(op => op.value === value))) field.value = value;
    if (field.id === 'feedback' && voiceEdit?.edit_token) {
      field.dataset.voiceEdit = voiceEdit.edit_token;
      const marker = previousFeedback?.dataset.voiceEdit ??
        (saved?.version === String(revision) ? saved.voiceEdit : undefined);
      if (marker !== voiceEdit.edit_token) {
        field.value = voiceEdit.editor_text;
        requestAnimationFrame(() => {
          if (!field.isConnected || field.disabled) return;
          field.focus({ preventScroll: true });
          field.setSelectionRange(field.value.length, field.value.length);
          revealReviewFeedback(field.closest('.fb-feedback-entry'));
        });
        continue;
      }
    }
    if (draft && draft === focused && !field.disabled) {
      field.focus({ preventScroll: true });
      if (field.setSelectionRange) field.setSelectionRange(draft.selectionStart, draft.selectionEnd);
    }
  }
  if (reviewScroll !== undefined && previousFeedback.dataset.version === String(revision)) {
    const main = root.querySelector('.rwin.po-live .main');
    if (main) main.scrollTop = reviewScroll;
  }
  if (surface?.type === 'review' && voiceEdit?.open) revealReviewVoice(root, oldVoiceState);
  if (focusedModel) root.querySelector('[data-next-model-choice]:not([disabled])')?.focus({ preventScroll: true });
  if (openModelMenu) {
    const token = CSS.escape(openModelMenu.dataset.generationToken);
    const menu = root.querySelector(`[data-next-model-menu][data-generation-token="${token}"]`);
    if (menu) {
      toggleModelMenu(menu.closest('.result'), menu.dataset.nextModelMenu);
      menu.querySelector('.fb-next-model-list').scrollTop = openModelMenu.querySelector('.fb-next-model-list').scrollTop;
    }
  }
  for (const password of passwords) {
    const nextInput = root.querySelector('#' + CSS.escape(password.id));
    if (nextInput) {
      password.disabled = nextInput.disabled;
      password.readOnly = false;
      nextInput.replaceWith(password);
    }
  }
  if (oldTestModel && oldId === surface?.id && surface?.model.page === 'providers') {
    const model = root.querySelector('#' + CSS.escape(oldTestModel.id));
    if (model && [...model.options].some(option => option.value === oldTestModel.value)) {
      model.value = oldTestModel.value;
    }
  }
  if (typedDraft) {
    const incoming = root.querySelector('#fb-draft:not([readonly])');
    if (incoming && incoming.value !== typedDraft.value) {
      incoming.value = typedDraft.value;
      incoming.dispatchEvent(new Event('input'));
    }
  }
  const continuationField = root.querySelector('#continuation-prefix');
  if (continuationDraft && continuationField) {
    continuationField.value = continuationDraft.value;
    if (continuationFocused) continuationField.focus({ preventScroll: true });
    continuationField.setSelectionRange(
      continuationDraft.selectionStart, continuationDraft.selectionEnd, continuationDraft.selectionDirection,
    );
  }
  const next = root.querySelector('.content-scroll');
  if (next) {
    next.dataset.page = surface.model.page;
    next.scrollTop = top || 0;
  }
  if (stageChanged && surface?.type === 'memory') {
    const focus = root.querySelector('[data-portrait-import] .t-title, [data-act=portrait_import_open]');
    if (focus) {
      focus.tabIndex = focus.matches('button') ? 0 : -1;
      focus.focus({preventScroll: true});
    }
  }
  const nextList = surface?.type === 'result' ? root.querySelector('.result .cands') : null;
  if (nextList) {
    nextList.scrollTop = resultScroll;
    const selected = nextList.querySelector('.cand.on[data-cand]');
    if (selected && (selectedWasVisible || selected.dataset.cand !== oldSelected?.dataset.cand)) {
      const bounds = nextList.getBoundingClientRect();
      const selectedTop = selected.getBoundingClientRect().top;
      if (selectedTop < bounds.top || selectedTop >= bounds.bottom) {
        nextList.scrollTop += selectedTop - bounds.top;
      }
    }
  }
  if (focusedGlassControl) {
    (root.querySelector(`[data-glass-control="${CSS.escape(focusedGlassControl)}"]`) ??
      root.querySelector('[data-glass-control="status"]'))?.focus({ preventScroll: true });
  }
  stopAppearancePreview = surface?.type === 'settings' && surface.model.page === 'appearance'
    ? observeAppearancePreview(root) : undefined;
}

function applyAppearance(fullRender = false) {
  const highContrast = preferences.high_contrast || forcedColors.matches ||
    preferences.transparency_reason === 'high_contrast';
  appearance.dataset.theme = theme;
  appearance.lang = lang === 'zh' ? 'zh-CN' : 'en';
  appearance.dataset.contrast = highContrast ? 'high' : 'normal';
  const glass = theme === 'glass' && !highContrast && preferences.transparency === true;
  appearance.dataset.transparency = glass ? 'on' : 'off';
  appearance.dataset.transparencyRequested = preferences.transparency_requested === false ? 'off' : 'on';
  appearance.dataset.transparencyReason = theme !== 'glass' ? 'theme_opaque'
    : glass ? 'active'
    : highContrast ? 'high_contrast' : preferences.transparency_reason ?? 'system_restricted';
  // The transparent preset overrides follow the solid rule in the frozen stylesheet.
  if (appearance.dataset.transparency === 'on') appearance.dataset.glass = preferences.glass_preset ?? 'frosted';
  else delete appearance.dataset.glass;
  if (fullRender || (surface?.type === 'settings' && surface.model.page === 'appearance')) render();
}

forcedColors.addEventListener('change', () => applyAppearance());
webview?.addEventListener('message', ({ data }) => {
  if (data?.po_shell === 'windows_colors_unavailable') {
    if (surface?.type === 'settings' && surface.model.page === 'appearance' && surface.id === data.id) {
      const message = root.querySelector('.po-windows-colors-error');
      if (message) message.hidden = false;
    }
    return;
  }
  if (data?.jsonrpc !== '2.0' || !['1.1.0', '1.0.0'].includes(data.contract_version) || !data.params) {
    cancelNavigation();
    surface = undefined;
    render();
    return;
  }
  const p = data.params;
  switch (data.method) {
    case 'surface.show':
      if (!surface || p.replaces !== surface.id || !['memory', 'settings'].includes(p.type)) cancelNavigation();
      surface = { version: data.contract_version, id: p.id, type: p.type, model: p.view_model,
        expires: performance.now() + 30000 };
      render(true);
      pageReceived();
      break;
    case 'surface.update':
      if (surface?.id === p.id) {
        surface.model = { ...surface.model, ...p.patch };
        render();
        pageReceived();
      }
      break;
    case 'surface.hide':
      if (surface?.id === p.id) {
        cancelNavigation();
        surface = undefined;
        render();
      }
      break;
    case 'theme.set': {
      const themeChanged = theme !== p.theme;
      preferences = p;
      theme = p.theme;
      applyAppearance(themeChanged);
      break;
    }
    case 'locale.set':
      if (lang !== p.lang) {
        lang = p.lang;
        applyAppearance(true);
      }
      break;
  }
});

root.addEventListener('pointerdown', event => {
  if (root.querySelector('.float, .capsule, .cap-peek') && event.target.closest('button, [role="button"]')) {
    event.preventDefault();
  }
});
function intent(name, args = {}) {
  let payload = args;
  if (surface?.type === 'settings' && surface.model.page === 'draft') {
    const field = root.querySelector('#fb-draft');
    if ((name === 'settings' || name === 'dismiss' || name === 'tutorial' && args.command === 'open') && field) {
      if (!draftFitsBridge(field)) {
        cancelNavigation();
        return;
      }
      payload = { ...args, draft: field.value };
    } else if (name === 'voice_input' && (args.command === 'start' || args.command === 'install')) {
      if (!field) return;
      payload = args.command === 'install'
        ? { command: 'install', token: args.token, text: field.value }
        : { ...args, text: field.value };
    }
  }
  webview?.postMessage({
    jsonrpc: '2.0',
    contract_version: surface.version,
    method: 'intent',
    params: { surface_id: surface.id, name, args: payload },
  });
}

// Pasting a long draft must not break the bridge or silently drop the tail.
// This limit is on Unicode code points, not UTF-16 code units.
function draftFitsBridge(field) {
  if ([...field.value].length <= 12000) return true;
  draftMessage(lang === 'zh'
    ? '草稿超过 12000 字，仍保留在这里。请先复制备份并缩短后再继续。'
    : 'This draft exceeds 12,000 characters. Copy a backup and shorten it before continuing.');
  field.focus({ preventScroll: true });
  return false;
}

function impressionLength(field, max) {
  if (!field) return false;
  if ([...field.value].length > max) {
    field.setCustomValidity(lang === 'zh' ? `最多 ${max} 字，请缩短后重试。` : `Shorten the text to ${max} characters.`);
    field.addEventListener('input', () => field.setCustomValidity(''), {once: true});
  }
  return field.reportValidity();
}

function draftMessage(text, tone = 'error') {
  const note = root.querySelector('#fb-draft-msg');
  if (!note) return;
  note.textContent = text;
  if (tone) note.dataset.tone = tone;
  else delete note.dataset.tone;
}

function keyHint(input, text, error = false) {
  const note = input.closest('.provider')?.querySelector('.po-key-note');
  if (!note) return;
  note.hidden = !text;
  note.classList.toggle('err', error);
  note.classList.remove('ok');
  note.textContent = text;
  if (error) input.setAttribute('aria-invalid', 'true');
  else input.removeAttribute('aria-invalid');
}

root.addEventListener('input', event => {
  if (event.target.matches?.('.prov-key')) keyHint(event.target, '');
});

function post(control) {
  if (!surface || !control || !root.contains(control) || control.closest(':disabled, [aria-disabled="true"]')) return false;
  const args = JSON.parse(control.dataset.args ?? '{}');
  const action = control.dataset.act;
  const draftPage = surface.type === 'settings' && surface.model.page === 'draft';
  const draftValues = draftPage ? (surface.model.values ?? {}) : {};
  if (action === 'manual_send') {
    const field = draftPage ? root.querySelector('#fb-draft') : null;
    if (!field || field.readOnly || field.disabled || args.token !== draftValues.manual_token) return false;
    const text = field.value;
    const count = [...text].length;
    const useful = [...text.trim()].length;
    const min = Number.isInteger(draftValues.manual_min) ? draftValues.manual_min : 1;
    const max = Number.isInteger(draftValues.manual_max) ? draftValues.manual_max : 12000;
    let problem = '';
    if (!text.trim()) {
      problem = lang === 'zh' ? '请先输入草稿内容，尚未发送。' : 'Enter a draft first. Nothing was sent.';
    } else if (useful < min) {
      problem = lang === 'zh' ? `去掉首尾空白后至少需要 ${min} 个字符，尚未发送。`
        : `Enter at least ${min} characters apart from leading and trailing spaces. Nothing was sent.`;
    } else if (count > max) {
      problem = lang === 'zh' ? `草稿最多 ${max} 个字符（当前 ${count} 个），请删减后再发送。`
        : `A draft can have at most ${max} characters (currently ${count}). Shorten it before sending.`;
    }
    if (problem) {
      draftMessage(problem, 'error');
      field.focus({ preventScroll: true });
      return false;
    }
    if (draftValues.portrait_attestation && root.querySelector('[data-field=portrait_author]')?.checked) {
      args.portrait_author = true;
    }
  }
  if (action === 'voice_input' && draftPage) {
    const field = root.querySelector('#fb-draft');
    if (!field || args.token !== draftValues.manual_token) return false;
    const active = ['opening', 'recording', 'transcribing'].includes(draftValues.voice_state);
    if (args.command === 'start') {
      if (typeof draftValues.voice_state !== 'string' || active || field.readOnly || !draftFitsBridge(field)) return false;
    } else if (args.command === 'install') {
      if (active || draftValues.voice_state === 'installing' || field.readOnly || !draftFitsBridge(field)) return false;
      if (!['uninstalled', 'incompatible', 'install_failed'].includes(draftValues.voice_state)) return false;
    } else if (args.command === 'stop' || args.command === 'cancel') {
      if (!active) return false;
    } else return false;
  }
  const opensReview = surface.type === 'result' && (action === 'review' || action === 'edit');
  if ((opensReview || (['result', 'review'].includes(surface.type) && versionActions.has(action))) && !args.candidate_token) {
    const index = args.index ?? surface.model.sel ?? 0;
    const token = surface.model.candidates?.[index]?.candidate_token;
    if (token) Object.assign(args, { index, candidate_token: token });
  }
  if (control.hasAttribute('data-fields')) {
    for (const field of control.closest('[data-form]').querySelectorAll('[name]')) {
      if (field.hasAttribute('data-next-model-choice')) continue;
      if (!control.hasAttribute('data-fields-unvalidated') && !field.reportValidity()) return false;
      args[field.name] = field.type === 'checkbox' ? field.checked
        : field.type === 'number' ? field.valueAsNumber : field.value;
    }
  }
  if (action === 'portrait_import_preview' || (action === 'portrait_impression' && args.operation === 'edit')) {
    const max = action === 'portrait_import_preview' ? 6000 : 200;
    if (!impressionLength(control.closest('[data-form]')?.querySelector('[name=text]'), max)) return false;
  } else if (action === 'portrait_import_save') {
    const review = control.closest('[data-portrait-import=review]');
    if (!review) return false;
    for (const row of review.querySelectorAll('[data-impression-preview]')) {
      if (row.querySelector('[data-impression-include]').checked
          && !impressionLength(row.querySelector('[name=text]'), 200)) return false;
    }
    args.rows = impressionRows(review);
    if (!args.rows.length) return false;
  }
  // A control may take one value from an input at click time (a key, a preference text).
  if (control.dataset.argsFrom) {
    const input = root.querySelector(control.dataset.argsFrom);
    if (input?.matches('.prov-key')) {
      const draft = input.value.trim();
      const saving = control.dataset.act === 'provider_save';
      if ((!draft && saving) || draft.length > 2560 || /[^!-~]/.test(draft)) {
        const feedback = !draft
          ? (lang === 'zh' ? '请先在这里输入 API 密钥。' : 'Enter an API key first.')
          : (lang === 'zh' ? '请检查密钥长度和格式，密钥中不能包含空格或换行。' : 'Check the key length and format. No spaces or line breaks.');
        keyHint(input, feedback, true);
        input.focus();
        return false;
      }
      if (saving) {
        keyHint(input, lang === 'zh' ? '正在保存…' : 'Saving…');
        control.disabled = true;
        input.readOnly = true;
      }
      if (draft) args.key = draft;
    } else if (typeof input?.value === 'string' && input.value.trim()) {
      args[control.dataset.argsKey || 'key'] = input.value;
    } else if (control.dataset.act !== 'provider_test') {
      input?.focus();
      return false;
    }
  }
  if ((action === 'manual_send' || action === 'voice_input') && draftPage) {
    if (action === 'manual_send' || args.command === 'start') {
      root.querySelector('#fb-draft').readOnly = true;
    }
    // The native picker can be cancelled without a response, so install stays unlocked.
    if (!(action === 'voice_input' && args.command === 'install')) {
      control.disabled = true;
      control.setAttribute('aria-busy', 'true');
    }
  }
  if (control.matches('.win.po-live .nav-item[data-nav]') && control.dataset.act === 'settings') {
    navigate(args.page);
  } else {
    intent(control.dataset.act, args);
  }
  return true;
}

root.addEventListener('change', event => {
  const modelChoice = event.target.closest('select[data-next-model-choice]:not([disabled])');
  if (modelChoice && surface?.type === 'review' && root.contains(modelChoice)) {
    intent('set_next_model', { ...JSON.parse(modelChoice.dataset.args), model: modelChoice.value || null });
    return;
  }
  const select = event.target.closest('select[data-change]');
  if (select && surface?.model.page === 'models') {
    intent(select.dataset.change, { index: Number(select.dataset.index), value: select.value });
  }
});

listenForBinding(root, intent, () => lang === 'zh');

function showCandidateCopyHint() {
  const hint = root.querySelector('[data-candidate-copy-only]');
  const choice = surface?.copyHint;
  if (hint && choice && (surface.model.sel ?? 0) === choice.index
      && surface.model.candidates?.[choice.index]?.candidate_token === choice.candidate_token) hint.hidden = false;
}

const candidateClick = listenForCandidateGesture(root, () => surface, intent, choice => {
  surface.copyHint = choice;
  showCandidateCopyHint();
});

root.addEventListener('click', event => {
  if (candidateClick(event)) return;
  // The composition host forwards the native second press so candidate rows can pair it.
  // Result controls still act once per double-click.
  if (surface?.type === 'result' && event.isTrusted && event.detail > 1) return;
  const appearanceControl = event.target.closest('[data-shell-appearance]');
  if (appearanceControl && surface?.type === 'settings' && surface.model.page === 'appearance') {
    const action = appearanceControl.dataset.shellAppearance;
    if (action === 'open_windows_colors' && !event.isTrusted) return;
    const message = root.querySelector('.po-windows-colors-error');
    if (message) message.hidden = true;
    webview?.postMessage({ po_shell: 'appearance', id: surface.id, action });
    return;
  }
  const control = event.target.closest('[data-act]');
  const auditExport = event.target.closest('[data-audit-export]');
  if (auditExport && surface?.model?.audit) {
    const blob = new Blob([JSON.stringify(surface.model.audit, null, 2)], { type: 'application/json' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'flowblown-audit.json';
    link.click();
    URL.revokeObjectURL(link.href);
    return;
  }
  const direction = event.target.closest('.fb-direction-chip[data-direction]');
  if (direction && surface?.type === 'review') {
    const feedback = root.querySelector('#feedback');
    if (!feedback || direction.disabled) return;
    const messages = {
      polish: ['Polish this wording with a substantive improvement while preserving meaning.', '在保留原意的前提下实质性润色，避免只换同义词。'],
      formal: ['Make the wording more formal while preserving the author’s intent.', '在保留原意的前提下让表达更正式。'],
      casual: ['Make the wording more natural and conversational while preserving the request.', '在保留请求的前提下让表达更自然、更口语化。'],
      shorten: ['Shorten the prompt without dropping facts, constraints or requested output.', '缩短提示词，但不要丢失事实、约束或输出要求。'],
      elaborate: ['Add only the details that the draft clearly supports. Do not invent facts.', '只补充原文明确支持的细节，不要编造事实。'],
      rephrase: ['Rephrase the prompt with a clearer structure while preserving every requirement.', '在保留全部要求的前提下重述提示词，让结构更清楚。'],
      translate: ['Translate the prompt to English while preserving facts, constraints and format.', '把提示词翻译成英文，保留事实、约束和格式。'],
    };
    const line = lang === 'zh' ? messages[direction.dataset.direction][1] : messages[direction.dataset.direction][0];
    const old = feedback.value.trim();
    feedback.value = old ? old + '\\n' + line : line;
    feedback.dispatchEvent(new Event('input', { bubbles: true }));
    feedback.focus({ preventScroll: true });
    return;
  }
  // Selecting a phrase inside a candidate must not rebuild its card on mouse-up.
  if (control?.dataset.act === 'select_candidate' && !document.getSelection()?.isCollapsed) return;
  post(control);
});

// Keys a surface advertises (surfaceKeys): Enter clicks its enabled Enter control; Escape posts
// its Escape intent. Only window surfaces are ever activated, so
// only they receive keys. The API key field has its own explicit Enter action.
document.addEventListener('keydown', event => {
  const key = { Escape: 'escape', Enter: 'enter' }[event.key];
  if (event.isComposing || event.repeat || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if ((key === 'enter' || event.key === ' ') && event.target.matches?.('[tabindex="0"]')
      && !event.target.matches('button,input,select,textarea,a[href],[contenteditable]')) {
    event.preventDefault();
    event.target.click();
    return;
  }
  if (!key) return;
  const openModelMenu = key === 'escape' && root.querySelector('[data-next-model-menu]:not([hidden])');
  if (openModelMenu) {
    toggleModelMenu(openModelMenu.closest('.result'));
    event.preventDefault();
    return;
  }
  if (key === 'enter' && event.target.matches?.('.prov-key')) {
    event.preventDefault();
    post(event.target.closest('.provider')?.querySelector('.prov-save'));
    return;
  }
  if (key === 'enter' && event.target.closest?.('input, textarea, select, button, [contenteditable], [role="button"]')) return;
  const keys = surface?.type === 'review' && surface.model.continuation
    ? { escape: 'dismiss' }
    : surface?.type === 'review' && surface.model.target?.writeback_reason
      ? { escape: 'back_compact' } : surface && surfaceKeys(surface.type);
  if (!keys) return;
  if (key === 'escape' && keys.escape) {
    intent(keys.escape);
    event.preventDefault();
  } else if (key === 'enter' && keys.enter && post(root.querySelector(`${keys.enter}[data-act]`))) {
    event.preventDefault();
  }
});
