import { action, escape, fragment } from './shared.js';
import { enableDraftMic } from '../additions/entry.js';
import { wordmark } from '../additions/wordmark.js';
import { mountTutorial } from '../additions/tutorial.js';
import { product } from '../product.js';

// Kit order of the scenario cards (kit/pages3.js) mapped to the app's scenario keys.
const SCENARIOS = ['development', 'everyday', 'learning', 'writing', 'work'];
const THEMES = ['dark', 'light', 'glass'];
const LANGUAGES = ['en', 'zh'];
const MODES = ['compact', 'expanded'];

function setAction(element, name, args = {}) {
  if (!element) return;
  element.dataset.act = name;
  if (Object.keys(args).length) element.dataset.args = JSON.stringify(args);
  if (!element.getAttribute('role')) element.setAttribute('role', 'button');
  element.style.cursor = 'pointer';
}

function select(items, index, { check = false } = {}) {
  items.forEach((item, position) => {
    const on = position === index;
    item.classList.toggle('on', on);
    if (item.hasAttribute('aria-checked')) item.setAttribute('aria-checked', String(on));
  });
  if (!check) return;
  // The kit draws the check mark only in its first card; move it to the chosen one.
  const mark = items.map(item => item.querySelector('.ck')).find(Boolean);
  if (mark && items[index]) items[index].appendChild(mark);
}

/**
 * The kit's five onboarding frames carry sample choices. Each choice is bound to the app's real
 * preference (contract 1.0.0 Onboarding view and set_preference), and sample content that would
 * misstate the user's setup (a connected model, placeholder shortcuts) is replaced by real values.
 */
export function onboarding(kit, model) {
  const { step = 0, ...preferences } = model;
  const root = fragment(kit.onboarding(step));
  // As for Settings, a data-free board is the unmodified design preview.
  // The desktop supplies its build, choices, provider state and bindings on every step.
  if (!Object.keys(preferences).length) return root;
  action(root, '.onb-head button', 'dismiss');
  if (model.build) {
    const identity = document.createElement('span');
    identity.className = 't-caption';
    const name = root.querySelector('.onb-head b');
    wordmark(name);
    identity.textContent = model.build.startsWith(product.name + ' ')
      ? model.build.slice(product.name.length + 1) : model.build;
    name.after(identity);
  }
  if (model.tutorial) {
    mountTutorial(kit, root, model.tutorial, kit.t('Practice guide', '练习中心'));
    return root;
  }
  action(root, '.onb-foot .primary', step === 4 ? 'onboarding_finish' : 'onboarding_next');
  action(root, '.onb-foot .ghost:first-child', 'onboarding_back');
  action(root, '.onb-foot .grow + .ghost', 'onboarding_skip');

  if (step === 0) {
    const skip = root.ownerDocument.createElement('button');
    skip.type = 'button';
    skip.className = 'btn ghost sm';
    skip.textContent = kit.t('Skip setup', '跳过设置');
    root.querySelector('.onb-foot .primary')?.before(skip);
    setAction(skip, 'tutorial', { command: 'skip_setup' });
    const [theme, language] = root.querySelectorAll('.onb-pick .seg');
    theme?.querySelectorAll('button').forEach((button, index) =>
      setAction(button, 'set_preference', { name: 'theme', value: THEMES[index] }));
    language?.querySelectorAll('button').forEach((button, index) =>
      setAction(button, 'set_preference', { name: 'language', value: LANGUAGES[index] }));
  }

  if (step === 1) {
    const cards = [...root.querySelectorAll('.onb-cards .scene')];
    cards.forEach((card, index) =>
      setAction(card, 'set_preference', { name: 'scenario', value: SCENARIOS[index] }));
    const chosen = SCENARIOS.indexOf(model.scenario);
    select(cards, chosen < 0 ? 0 : chosen, { check: true });
  }

  if (step === 2) {
    const cards = [...root.querySelectorAll('.onb-modes .mode')];
    cards.forEach((card, index) =>
      setAction(card, 'set_preference', { name: 'overlay_mode', value: MODES[index] }));
    const chosen = MODES.indexOf(model.overlay_mode);
    select(cards, chosen < 0 ? 0 : chosen);
  }

  if (step === 3) {
    const intro = root.querySelector('.onb-body > .t-desc');
    if (intro) intro.textContent = model.offline
      ? kit.t('Offline demo uses sample responses. No API key is needed.', '离线演示使用示例回复，无需 API 密钥。')
      : kit.t('Skip this step to type or use an optional offline voice pack. Optimization requires a key, stored in Windows Credential Manager.',
        '打字或使用可选的离线语音包都能跳过这一步。优化需要密钥，密钥保存在 Windows 凭据管理器中。');
    const rows = root.querySelectorAll('.group .row');
    // Keys are entered in Settings > Providers (Windows Credential Manager); never a sample key.
    const keyControl = rows[1]?.querySelector('.ctl');
    const keyHint = rows[1]?.querySelector('.t-desc');
    if (keyHint) keyHint.textContent = model.offline
      ? kit.t('Open the live version to save keys.', '请用正式入口保存密钥。')
      : kit.t('Choose a model after saving. Optimization may incur charges.', '保存后选择模型，主动优化时可能产生费用。');
    if (keyControl) {
      keyControl.innerHTML = `<button class="btn secondary sm">${kit.I('providers')}${model.offline
        ? kit.t('View providers', '查看供应商') : model.model_connected
        ? kit.t('Manage keys', '管理密钥') : kit.t('Add a key', '添加密钥')}</button>`;
      setAction(keyControl.querySelector('button'), 'providers');
    }
    const provider = rows[0]?.querySelector('.ctl .field');
    setAction(provider, 'providers');
    if (model.provider_label && provider) provider.querySelector('span').textContent = model.provider_label;
    const connection = rows[2]?.querySelector('.ctl');
    if (connection) {
      connection.innerHTML = model.offline ? kit.chip(kit.t('Offline demo', '离线演示'), 'neutral') : model.model_connected
        ? kit.chip(kit.t('Key stored', '已保存密钥'), 'success', 'check')
        : kit.chip(kit.t('Not set up yet', '尚未设置'), 'warning', 'warning');
    }
  }

  if (step === 4) {
    const manual = model.manual_available === true;
    const shortcut = kit.kbd((model.shortcut ?? []).map(escape));
    const tip = root.querySelector('.onb-try .tip');
    if (tip) tip.innerHTML = model.capsule_shortcut?.length
      ? `${kit.t('Show capsule', '展开优化胶囊')} ${kit.kbd(model.capsule_shortcut.map(escape))}`
      : `${kit.t('Optimize selection', '优化选中文本')} ${shortcut}`;
    const hints = root.querySelector('.onb-keys');
    const side = model.side_button ?? 'xbutton2';
    const mode = model.entry_mode ?? 'hybrid';
    if (hints) {
      const dot = mode === 'docked' ? kit.t('Docked Dot', '屏幕边缘圆点') : kit.t('Dot beside the text field', '输入框旁的圆点');
      const button = side === 'xbutton1' ? kit.t('Back', '后退键') : kit.t('Forward', '前进键');
      hints.innerHTML = (['shortcut', 'legacy'].includes(mode) ? '' : `<span><span class="kbd">●</span> ${dot}</span>`)
        + `<span>${shortcut} ${kit.t('Optimize selection', '优化选中文本')}</span>`
        + (side === 'off' ? '' : `<span><span class="kbd">${button}</span> ${kit.t('mouse button', '鼠标侧键')}</span>`);
    }
    const desc = root.querySelector('.onb-body .t-desc');
    if (desc) desc.textContent = manual
      ? kit.t('Type a draft, or add the offline voice pack for dictation. In other apps, use the capsule or a shortcut.',
        '在这里写稿，加装离线语音包后也能录音。选中其他应用里的文字，可用胶囊或快捷键优化。')
      : kit.t(
        'Try opening the capsule below. To optimize, select text in a supported editor and click Optimize there.',
        '点击下方圆点试着展开胶囊。需要优化时，请在支持的编辑器中选中文字，再点击优化。');
    const stage = root.querySelector('.onb-try');
    if (manual) {
      const title = root.querySelector('.onb-body > .t-subtitle');
      if (title) title.textContent = kit.t('Where would you like to start?', '从哪里开始？');
      const lastStep = root.querySelector('.onb-prog span:last-child');
      if (lastStep?.lastChild?.nodeType === 3) lastStep.lastChild.textContent = kit.t('Start', '开始');
      stage?.classList.add('fb-onb-example');
      if (stage) {
        const note = document.createElement('div');
        note.className = 'fb-onb-example-note';
        note.innerHTML = `${kit.I('hybrid', 's14')}<span>${kit.t('Other apps · Click the purple dot to preview the capsule.', '外部选文示例 · 点击紫色圆点预览胶囊')}</span>`;
        stage?.after(note);
      }
      const primary = root.querySelector('.onb-foot .primary');
      if (primary) primary.textContent = kit.t('Write or dictate', '写草稿或录音');
      setAction(primary, 'onboarding_finish', { draft: true });
      const secondary = root.ownerDocument.createElement('button');
      secondary.type = 'button';
      secondary.className = 'btn ghost sm fb-onb-secondary';
      secondary.textContent = kit.t('Use an external editor', '用外部编辑器');
      primary?.before(secondary);
      setAction(secondary, 'onboarding_finish');
    }
    const dot = stage?.querySelector('.cap-peek');
    if (dot) {
      dot.tabIndex = 0;
      const reset = () => {
        stage.querySelector('.capsule')?.remove();
        dot.hidden = false;
        if (tip) tip.hidden = false;
      };
      dot.addEventListener('click', () => {
        dot.hidden = true;
        if (tip) tip.hidden = true;
        const sample = fragment(kit.capsule({ settings: true, style: 'position:absolute; right:0; top:-46px' }));
        sample.querySelector('.capsule').setAttribute('aria-label', product.name);
        sample.querySelector('.opt').disabled = true;
        if (manual) setAction(enableDraftMic(kit, sample), 'onboarding_finish', { draft: true });
        sample.querySelector('.cbtn:last-child').addEventListener('click', reset);
        setAction(sample.querySelector('.cbtn:nth-of-type(3)'), 'providers');
        stage.append(sample);
      });
    }
    const practice = root.ownerDocument.createElement('button');
    practice.type = 'button';
    practice.className = 'btn secondary sm';
    practice.textContent = kit.t('Practice guide', '练习中心');
    root.querySelector('.onb-foot .primary')?.before(practice);
    setAction(practice, 'tutorial', { command: 'practice' });
  }
  return root;
}

onboarding.keys = { escape: 'dismiss' };
