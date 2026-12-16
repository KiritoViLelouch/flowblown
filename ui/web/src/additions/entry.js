import { action, fragment } from '../surfaces/shared.js';

// A microphone icon opens an editable draft. Starting capture always takes
// a separate, explicit click inside the draft.
export function enableDraftMic(kit, root) {
  const mic = root.querySelector('.cbtn.is-disabled');
  if (!mic) return;
  mic.classList.remove('is-disabled');
  mic.querySelector('.soon')?.remove();
  mic.removeAttribute('aria-disabled');
  const label = kit.t('Record in draft', '在草稿中录音');
  mic.setAttribute('aria-label', label);
  mic.title = label;
  return mic;
}

export function wireCapsule(kit, root, model) {
  action(root, '.opt:not(.busy)', 'optimize');
  const [settings, close] = root.querySelectorAll('.cbtn:not(.is-disabled)');
  settings.dataset.act = 'settings';
  settings.title = kit.t('Settings', '设置');
  close.dataset.act = 'dismiss';
  const mic = model.voice_draft && enableDraftMic(kit, root);
  if (mic) {
    mic.dataset.act = 'settings';
    mic.dataset.args = JSON.stringify({ page: 'draft' });
  }
  if (model.continuation && !model.busy) {
    root.querySelector('.opt')?.after(fragment(`<button type="button" class="fb-continue"
      data-act="open_continuation" title="${kit.t('Continue in my style', '按我的习惯接着写')}">
      ${kit.t('Continue', '接着写')}</button>`));
  }
  if (model.has_result) {
    const label = kit.t('Reopen last result', '重新打开上次结果');
    settings.after(fragment(`<button type="button" class="cbtn fb-reopen" data-act="reopen"
      aria-label="${label}" title="${label}">${kit.I('history')}</button>`));
  }
}

// Keep the existing kit actions. There is one sparkle, on the same button throughout.
export function entry(kit, model, open) {
  const tree = fragment(kit.capsule({ ...model, settings: true }));
  const plate = tree.firstElementChild;
  plate.classList.add('fb-entry', 'po-live');
  plate.dataset.side = model.entry_side;
  plate.dataset.requested = open ? 'yes' : 'no';
  const toggle = fragment(`<button class="fb-entry-dot" tabindex="-1"
    aria-label="${open ? kit.t('Collapse', '收起') : kit.t('Open optimizer', '展开优化胶囊')}"
    aria-expanded="${open}" data-act="${open ? 'dismiss' : 'open_capsule'}">
    <span class="orb">${kit.I('sparkle-solo')}</span></button>`);
  const tools = document.createElement('div');
  tools.className = 'fb-entry-tools';
  tools.inert = true;
  for (const el of plate.querySelectorAll('button')) tools.append(el);
  tools.querySelector('.opt .ico')?.remove();
  if (open) wireCapsule(kit, tools, model);
  plate.replaceChildren(toggle, tools);
  return tree;
}

// A WebView can change monitor scale without a new entry model.
const observedRoots = new WeakSet();
function followEntryScale(root) {
  if (observedRoots.has(root)) return;
  observedRoots.add(root);
  const view = root.ownerDocument.defaultView;
  const update = () => {
    const scale = view.devicePixelRatio || 1;
    root.style.setProperty('--fb-dpr', String(scale));
    view.matchMedia(`(resolution: ${scale}dppx)`).addEventListener('change', update, { once: true });
  };
  update();
}

export function mountEntry(root, next) {
  followEntryScale(root);
  const incoming = next.firstElementChild;
  const open = incoming.dataset.requested === 'yes';
  let plate = root.firstElementChild;
  if (!plate?.matches('.fb-entry')) {
    root.replaceChildren(next);
    plate = incoming;
    const motion = e => {
      if (e.target === plate && e.propertyName === 'width') {
        plate.classList.toggle('moving', e.type === 'transitionrun');
      }
    };
    for (const event of ['transitionrun', 'transitionend', 'transitioncancel']) {
      plate.addEventListener(event, motion);
    }
  } else {
    plate.dataset.side = incoming.dataset.side;
    const toggle = plate.querySelector('.fb-entry-dot');
    for (const attr of ['aria-label', 'aria-expanded', 'data-act']) {
      toggle.setAttribute(attr, incoming.querySelector('.fb-entry-dot').getAttribute(attr));
    }
    if (open) plate.querySelector('.fb-entry-tools').replaceWith(incoming.querySelector('.fb-entry-tools'));
  }
  const tools = plate.querySelector('.fb-entry-tools');
  // Force the resting geometry before starting a first expansion by shortcut.
  // The layout observer sends the actual changing border box to the native host.
  const width = Math.ceil(tools.getBoundingClientRect().width);
  plate.style.setProperty('--fb-tools-w', width + 'px');
  plate.dataset.open = open ? 'yes' : 'no';
  plate.dataset.requested = plate.dataset.open;
  tools.inert = !open;
  window.dispatchEvent(new Event('po-plate-ready'));
}
