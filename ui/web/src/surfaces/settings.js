import { action, fragment } from './shared.js';
import { installLivePages } from './settings-pages.js';
import { wordmark } from '../additions/wordmark.js';
import { entry } from '../additions/entry.js';
import { wireDraft } from '../additions/manual-draft.js';

const THEMES = ['dark', 'light', 'glass'];
const SCENARIOS = ['development', 'everyday', 'learning', 'writing', 'work', 'professional'];
const TRIGGERS = ['inline', 'docked', 'hybrid', 'shortcut'];
const OUTCOMES = ['all', 'verified', 'not_replaced', 'unconfirmed'];
function pageData(page, model) {
  if (!model.values) return undefined;
  if (page === 'providers') return { providers: model.providers ?? [],
    catalog: model.values.catalog, slots: model.values.slots,
    shortcuts: model.values.shortcuts, shortcut_states: model.values.shortcut_states,
    manual_available: model.values.manual_available, return_to: model.return_to };
  if (page === 'profiles') {
    return { ...model.values, profiles: model.profiles ?? [], style_entries: model.style_entries ?? [] };
  }
  if (page === 'history') {
    return { ...model.values, history: model.history ?? [], history_filter: model.history_filter ?? 'all' };
  }
  return { ...model.values };
}

function setAction(element, name, args = {}) {
  if (!element) return;
  element.dataset.act = name;
  if (Object.keys(args).length) element.dataset.args = JSON.stringify(args);
}

function each(root, selector, callback) {
  root.querySelectorAll(selector).forEach(callback);
}

// Replace the kit's planned voice row with the single live Draft & voice entry.
function installDraftNav(kit, root, model, active) {
  const sidebar = root.querySelector('.sidebar');
  if (!sidebar) return;
  sidebar.querySelector('[data-nav="voice"]')?.remove();
  const canDraft = active === 'memory' ? model.manual_available : model.values?.manual_available;
  if (canDraft !== true) return;
  const button = root.ownerDocument.createElement('button');
  button.type = 'button';
  button.className = 'nav-item fb-draft-nav';
  button.dataset.nav = 'draft';
  button.setAttribute('role', 'tab');
  const on = active === 'draft';
  button.classList.toggle('active', on);
  button.setAttribute('aria-selected', String(on));
  button.innerHTML = `${kit.I('mic')}<span>${kit.t('Draft & voice', '草稿与语音')}</span>`;
  const first = sidebar.querySelector('[data-nav], .nav-label');
  sidebar.insertBefore(button, first ?? sidebar.querySelector('.grow'));
}

function wire(kit, root, page, model) {
  const values = model.values ?? {};
  if (page === 'general') {
    if (values.build && values.scenario && !model.return_to) {
      const guide = root.ownerDocument.createElement('button');
      guide.type = 'button';
      guide.className = 'btn secondary sm fb-tutorial-launch';
      guide.dataset.tutorialOpen = 'general';
      guide.textContent = kit.t('Tutorials', '功能教程');
      setAction(guide, 'tutorial', { command: 'open' });
      root.querySelector('.page-head')?.append(guide);
    }
    const segments = root.querySelectorAll('.content .seg');
    const candidates = segments[0];
    if (candidates) {
      candidates.querySelectorAll('button').forEach((button, index) => {
        button.disabled = !!values.same_model;
        setAction(button, 'set_preference', { name: 'candidate_count', value: index + 1 });
      });
    }
    const sameModel = root.querySelector('.content .section .group .row:nth-child(2) .toggle');
    setAction(sameModel, 'set_preference', { name: 'same_model', value: !values.same_model });
    each(root, '.scenarios .scn', (card, index) => {
      setAction(card, 'set_preference', { name: 'scenario', value: SCENARIOS[index] });
    });
    each(root, '[data-professional-mode]', (control) => {
      if (control.tagName === 'SELECT') control.value = values.professional_mode ?? 'assist';
      const choose = () => {
        setAction(control, 'set_preference', { name: 'professional_mode', value: control.value });
        control.click();
      };
      setAction(control, 'set_preference', { name: 'professional_mode', value: control.value || 'assist' });
      control.addEventListener('change', choose);
    });
    each(root, '.theme-quick-row .theme-quick', (card, index) => {
      setAction(card, 'set_preference', { name: 'theme', value: THEMES[index] });
    });
    const trigger = segments[1];
    if (trigger) {
      trigger.querySelectorAll('button').forEach((button, index) => {
        setAction(button, 'set_preference', { name: 'trigger_mode', value: TRIGGERS[index] });
      });
    }
  } else if (page === 'appearance') {
    each(root, '.theme-cards .theme-card', (card, index) => {
      setAction(card, 'set_preference', { name: 'theme', value: THEMES[index] });
    });
  } else if (page === 'providers') {
    each(root, '.provider', block => {
      const provider = block.dataset.provider;
      const data = model.providers?.find(p => p.name === provider);
      if (data?.offline) {
        block.querySelectorAll('button:not(.prov-models),input,select').forEach(el => { el.disabled = true; });
        block.querySelector('.field-label').textContent = kit.t('Open FlowBlown.exe to save keys', '请用 FlowBlown.exe 保存密钥');
      }
      if (data?.status === 'connection_pending') {
        block.querySelectorAll('button:not(.prov-models),input,select').forEach(el => { el.disabled = true; });
      }
      const input = block.querySelector('.prov-key');
      const selector = input ? '#' + CSS.escape(input.id) : undefined;
      const testModel = block.querySelector('.prov-test-model');
      const save = block.querySelector('.prov-save');
      const test = block.querySelector('.prov-test');
      setAction(save, 'provider_save', { provider });
      setAction(test, 'provider_test', { provider });
      // WebRuntime asks the baseline "Delete the saved key for …?" question before deleting.
      setAction(block.querySelector('.prov-delete'), 'provider_delete', { provider, confirmed: true });
      setAction(block.querySelector('.prov-models'), 'settings', { page: 'models' });
      const next = block.querySelector('.prov-next');
      if (next) {
        const sync = () => {
          next.hidden = !!(input && input.value.length) || data?.status === 'connection_pending';
        };
        input?.addEventListener('input', sync);
        sync();
        setAction(next.querySelector('.prov-next-pick'), 'settings', { page: 'models' });
        setAction(next.querySelector('.prov-next-shortcuts'), 'settings', { page: 'shortcuts' });
        const manual = values.manual_available === true;
        setAction(next.querySelector('.prov-done'), manual ? 'settings' : 'dismiss', manual ? { page: 'draft' } : {});
      }
      if (selector && save) save.dataset.argsFrom = selector;
      if (testModel && test) {
        test.dataset.argsFrom = '#' + CSS.escape(testModel.id);
        test.dataset.argsKey = 'model';
      } else if (selector && test) {
        test.dataset.argsFrom = selector;
      }
    });
  } else if (page === 'profiles') {
    each(root, '.list .li[data-profile-id]', item => {
      setAction(item, 'profile_select', { id: item.dataset.profileId });
    });
    const input = root.querySelector('.style-input');
    const remember = root.querySelector('.style-remember');
    if (input && remember) {
      setAction(remember, 'style_remember');
      remember.dataset.argsFrom = '.style-input';
      remember.dataset.argsKey = 'text';
    }
  } else if (page === 'language') {
    const segment = root.querySelector('.content .seg');
    if (segment) {
      const buttons = segment.querySelectorAll('button');
      setAction(buttons[0], 'set_preference', { name: 'language', value: 'system' });
      setAction(buttons[1], 'set_preference', { name: 'language', value: 'en' });
      setAction(buttons[2], 'set_preference', { name: 'language', value: 'zh' });
    }
  } else if (page === 'draft') {
    wireDraft(kit, root, model);
  } else if (page === 'history') {
    const keep = root.querySelector('[data-live="history_enabled"] .toggle');
    setAction(keep, 'set_preference', { name: 'history_enabled', value: !values.history_enabled });
    const filter = root.querySelector('.hist-bar .seg');
    if (filter) {
      filter.querySelectorAll('button').forEach((button, index) => {
        setAction(button, 'history_filter', { outcome: OUTCOMES[index] });
      });
    }
    const legacy = root.querySelector('[data-live="legacy_trigger"] .toggle');
    setAction(legacy, 'set_preference', {
      name: 'trigger_mode', value: values.trigger_mode === 'legacy' ? 'hybrid' : 'legacy',
    });
    const hover = root.querySelector('[data-live="chip_hover_only"] .toggle');
    setAction(hover, 'set_preference', { name: 'chip_hover_only', value: !values.chip_hover_only });
  }
}

// Preserve only the selected provider name through status updates. Secrets
// live solely in the field until save/test and never in page state.
let selectedProvider;
let providerFocus;
export function settings(kit, model) {
  const { page, state } = model;
  const [active, sub] = page.split('-');
  if (page !== 'providers') selectedProvider = undefined;
  installLivePages(kit);
  const builder = kit.pages[page] ?? kit.pages[active];
  if (!builder) throw new Error('Unknown settings page');
  const data = page === 'memory'
    ? (model.preferences !== undefined || model.consented !== undefined
      ? { state, preferences: model.preferences ?? [], consented: !!model.consented }
      : undefined)
    : pageData(page, model);
  const body = model.loading
    ? `<header class="page-head" role="status" aria-busy="true"><div class="po-pending-title">${
        page === 'memory' ? kit.t('Memory Center', '记忆中心') : kit.t('Privacy', '隐私')
      }</div><div class="t-desc">${kit.t('Reading local settings…', '正在读取本地设置…')}</div></header>`
    : page === 'memory' ? builder(state ?? sub, model.build ? model : data) : builder(data);
  const root = fragment(kit.window({ active, body }));
  installDraftNav(kit, root, model, active);
  for (const item of root.querySelectorAll('[data-nav]:not([data-nav="voice"])')) {
    item.dataset.act = 'settings';
    item.dataset.args = JSON.stringify({ page: item.dataset.nav });
  }
  if (model.build || model.values?.build) {
    const sidebar = root.querySelector('.sidebar');
    const guide = root.ownerDocument.createElement('button');
    guide.type = 'button';
    guide.className = 'nav-item fb-tutorial-nav';
    guide.dataset.nav = 'tutorial';
    guide.dataset.tutorialOpen = 'sidebar';
    guide.innerHTML = `${kit.I('book')}<span>${kit.t('Tutorials', '功能教程')}</span>`;
    setAction(guide, 'tutorial', { command: 'open' });
    sidebar.prepend(guide);
    wordmark(root.querySelector('.titlebar .app-name'));
    root.querySelector('.sidebar-foot').textContent = model.build ?? model.values.build;
    root.querySelector('.win').classList.add('po-live');
    // Live illustrations follow the shipped size and controls. They never send intents.
    each(root, '.preview-stage .capsule, .pane-body .capsule', sample => {
      const preview = entry(kit, { entry_side: 'right', settings: true, voice_draft: model.values?.manual_available }, true).firstElementChild;
      preview.inert = true;
      preview.dataset.open = 'yes';
      preview.classList.remove('po-live');
      preview.classList.add('fb-preview');
      preview.querySelector('.opt').textContent = sample.querySelector('.opt').textContent;
      each(preview, '[data-act]', button => button.removeAttribute('data-act'));
      sample.replaceWith(preview);
    });
    const about = root.querySelector('.po-about');
    if (about) wordmark(about.querySelector('summary > span'));
    about?.addEventListener('toggle', () => {
      if (about.open) about.scrollIntoView({block:'nearest'});
    });
  }
  if (page === 'privacy' && !model.loading) {
    const policySave = root.querySelector('[data-act=memory_policy]');
    const policyForm = policySave && policySave.closest('[data-form]');
    if (policyForm) {
      const policyStatus = root.querySelector('[data-policy-status]');
      const policyDirty = () => {
        for (const input of policyForm.querySelectorAll('input')) {
          if (input.type === 'checkbox') {
            if (input.checked !== input.defaultChecked) return true;
          } else if (input.type === 'number') {
            if (Number(input.value) !== Number(input.defaultValue)) return true;
          } else if (input.value !== input.defaultValue) {
            return true;
          }
        }
        return false;
      };
      const refreshPolicy = () => {
        const dirty = policyDirty();
        policySave.disabled = !dirty;
        policySave.textContent = dirty
          ? kit.t('Save permissions','保存权限')
          : kit.t('Saved','已保存');
        if (policyStatus) {
          policyStatus.textContent = dirty
            ? kit.t('Not saved yet','尚未生效')
            : kit.t('Change something to save','更改后可保存');
        }
        const resume = policyForm.querySelector('[data-act=memory_source][data-args*=resume_local]');
        if (resume) {
          const enabled = Boolean(model.values?.privacy?.policy?.enabled);
          resume.disabled = dirty || !enabled;
          const note = resume.closest('.row')?.querySelector('.t-desc');
          if (note) {
            note.textContent = dirty
              ? kit.t('Save permissions or undo unsaved changes first.', '请先保存权限或撤回未保存的更改。')
              : !enabled
                ? kit.t('Select Remember on this PC and save permissions first.', '请先勾选“在本机记住”并保存权限。')
                : kit.t('Only new edits and feedback can be saved locally. Cloud learning stays off for this source.', '仅在本机记录今后的编辑与反馈，不会开启云端学习。');
          }
        }
      };
      policyForm.addEventListener('input', refreshPolicy);
      policyForm.addEventListener('change', refreshPolicy);
      refreshPolicy();
    }
  }
  if (page === 'providers' && model.values?.build) {
    const options = root.querySelectorAll('.list .li');
    const blocks = root.querySelectorAll('.provider');
    const select = index => {
      selectedProvider = blocks[index]?.dataset.provider;
      options.forEach((item, i) => {
        item.classList.toggle('on', i === index);
        item.setAttribute('aria-pressed', String(i === index));
      });
      blocks.forEach((item, i) => { item.hidden = i !== index; });
    };
    options.forEach((item, i) => {
      item.tabIndex = 0;
      item.setAttribute('role','button');
      item.addEventListener('click', () => select(i));
      item.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        select(i);
      });
    });
    const focus = model.provider_focus;
    if (focus && focus !== providerFocus) {
      selectedProvider = focus.split(':', 1)[0];
      providerFocus = focus;
    }
    const previous = Array.from(blocks).findIndex(block => block.dataset.provider === selectedProvider);
    select(previous >= 0 ? previous : 0);
  }
  wire(kit, root, page, model);
  action(root, '.winctl .close', 'dismiss');
  if (model.return_to) {
    const label = model.return_to === 'continuation' ? kit.t('Return to continuation', '返回续写')
      : kit.t('Return to results', '返回优化结果');
    const back = root.querySelector('.winctl .close');
    back?.setAttribute('aria-label', label);
    if (back) {
      back.title = label;
      const button = back.ownerDocument.createElement('button');
      button.type = 'button';
      button.className = 'btn ghost sm fb-settings-return';
      button.textContent = label;
      setAction(button, 'dismiss');
      root.querySelector('.page-head')?.append(button);
    }
  }
  return root;
}
