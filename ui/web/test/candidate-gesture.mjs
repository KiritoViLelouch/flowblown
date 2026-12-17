import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import test from 'node:test';

// Run the real host listeners against a replacement DOM and a recording bridge.
// Surface rendering is stubbed so these tests need no browser, network or Windows input.
const toModule = source => `data:text/javascript,${encodeURIComponent(source)}`;
const modules = registerHooks({ resolve(specifier, context, next) {
  if (context.parentURL?.endsWith('/src/host.js')) {
    if (specifier === './product.js') return { shortCircuit: true, url: toModule('export const product = {};') };
    if (specifier === './surfaces/index.js') return { shortCircuit: true, url: toModule(`
      export const renderSurface = (...args) => globalThis.fixture.render(...args);
      export const surfaceKeys = () => undefined;
    `) };
  }
  return next(specifier, context);
} });

function listeners(extra = {}) {
  const events = new Map();
  return Object.assign({
    addEventListener(name, fn) { events.set(name, [...(events.get(name) ?? []), fn]); },
    emit(name, props) { for (const fn of events.get(name) ?? []) fn(props); },
  }, extra);
}

function node(dataset = {}, selectors = [], parent) {
  return {
    dataset, parent,
    matches(list) { return list.split(/,\s*/).some(selector => selectors.includes(selector)); },
    closest(list) { return this.matches(list) ? this : parent?.closest(list) ?? null; },
    contains(value) { return value === this || this.containsParent(value); },
    containsParent(value) { return !!value?.parent && this.contains(value.parent); },
    setAttribute() {}, hasAttribute() { return false; },
  };
}

const calls = [];
let selected = 0;
let address, nextSurface = 0;
let model;
let selection;
const root = listeners({
  querySelector(selector) { return this.firstElementChild?.querySelector(selector) ?? null; },
  querySelectorAll() { return []; },
  replaceChildren(view) { this.firstElementChild = view; },
  contains(value) { return this.firstElementChild?.contains(value) ?? false; },
});
globalThis.document = listeners({
  querySelector: () => root,
  documentElement: { dataset: {}, classList: { contains: () => false } },
  getSelection: () => selection,
});
globalThis.window = listeners({ devicePixelRatio: 1 });
globalThis.matchMedia = () => listeners({ matches: false });
globalThis.chrome = { webview: listeners({ postMessage: data => calls.push(data.params) }) };
globalThis.fixture = { render(_type, incoming) {
  const view = node();
  view.hint = { hidden: true };
  view.cards = incoming.candidates.map((_, index) => {
    const card = node({ candidateGesture: String(index), act: 'select_candidate', args: JSON.stringify({ index }) },
      ['[data-candidate-gesture]', '[data-act]'], view);
    card.copy = node({ act: 'copy', args: JSON.stringify({ index }) }, ['button', '[data-act]'], card);
    card.text = node({}, [], card);
    return card;
  });
  view.querySelector = selector => selector === '[data-candidate-copy-only]' ? view.hint : null;
  return view;
} };
await import('../src/host.js');
modules.deregister();

function message(method, params) {
  chrome.webview.emit('message', { data: { jsonrpc: '2.0', contract_version: '1.1.0', method, params } });
}

function show(type = 'result', canReplace = true) {
  calls.length = 0;
  selected = 0;
  address = type + '-' + ++nextSurface;
  model = { sel: 0, can_replace: canReplace, candidates: ['a', 'b'].map(candidate_token => ({
    status: 'ready', candidate_token, generation_token: candidate_token + '-generation',
  })) };
  selection = { isCollapsed: true, removeAllRanges() { this.isCollapsed = true; } };
  message('surface.show', { id: address, type, view_model: model });
}

function update(patch) {
  model = { ...model, ...patch };
  message('surface.update', { id: address, patch });
}

function click(target, stamp, { movement = 0, hold = 30, word = false, wordEnd = target,
  automaticWord = false, ...props } = {}) {
  const event = {
    isTrusted: true, isPrimary: true, pointerType: 'mouse', pointerId: 1, screenX: 100, screenY: 100,
    timeStamp: stamp, button: 0, buttons: 1, detail: 1, target,
    preventDefault() {}, stopImmediatePropagation() {}, ...props,
  };
  root.emit('pointerdown', event);
  const mouseDown = { ...event, preventDefault() { this.defaultPrevented = true; } };
  root.emit('mousedown', mouseDown);
  if (movement) document.emit('pointermove', { ...event, screenX: event.screenX + movement });
  if (word || (automaticWord && !mouseDown.defaultPrevented)) {
    Object.assign(selection, { isCollapsed: false, anchorNode: target, focusNode: wordEnd });
  }
  root.emit('pointerup', { ...event, buttons: 0, timeStamp: stamp + hold });
  root.emit('click', { ...event, buttons: 0, timeStamp: stamp + hold + 1 });
  const last = calls.at(-1);
  if (last?.name === 'select_candidate' && last.args.index !== selected) {
    selected = last.args.index;
    update({ sel: selected });
  }
  return mouseDown.defaultPrevented === true;
}

const card = index => root.firstElementChild.cards[index];
const names = () => calls.map(call => call.name);

function showSingleResult() {
  show();
  update({ candidates: [model.candidates[0]] });
  delete card(0).dataset.act;
  card(0).matches = selector => ['[data-candidate-gesture]', '.rtext'].includes(selector);
}

test('the passive Windows result forwards the OS double-click message as the second press', () => {
  const shell = '../../../shell/PromptOptimizer.Shell/';
  const source = file => readFileSync(new URL(shell + file, import.meta.url), 'utf8');
  const forward = source('FloatingSurfaceWindow.cs').split('protected override bool ForwardPointer')[1];
  const secondPress = /case Native\.WM_LBUTTONDBLCLK when Kind == SurfaceKind\.Result:\s*case Native\.WM_LBUTTONDOWN:[^;]+LeftButtonDoubleClick[^;]+LeftButtonDown;\s*Capture = true;/;
  assert.ok(secondPress.test(forward), 'only the passive result forwards and captures the OS second press');
  assert.match(source('NativeMethods.cs'), /WM_LBUTTONDBLCLK\s*=\s*0x0203\b/);
  assert.match(forward, /case Native\.WM_LBUTTONUP:\s*kind = CoreWebView2MouseEventKind\.LeftButtonUp;\s*Capture = false;/);
  assert.match(forward, /if \(kind is CoreWebView2MouseEventKind\.LeftButtonDown or CoreWebView2MouseEventKind\.LeftButtonDoubleClick\)\s*LeftDown = PointToScreen\(point\);/);
  assert.match(forward, /_controller\.SendMouseInput\(\s*kind,[^;]+client\);/);
});

test('a native second click on a result control does not dispatch it again', () => {
  show();
  click(card(0).copy, 100);
  update({ copied: true });
  click(card(0).copy, 220, { detail: 2 });
  click(card(0).copy, 800);
  assert.deepEqual(names(), ['copy', 'copy']);
});

test('a single click selects and a second click on the redrawn card replaces exactly its version', () => {
  for (const type of ['result', 'review']) {
    show(type);
    const original = card(1);
    click(original.text, 100);
    assert.deepEqual(names(), ['select_candidate']);
    assert.notEqual(card(1), original);
    click(card(1).text, 240, { word: true });
    assert.deepEqual(calls[1], { surface_id: address, name: 'replace',
      args: { index: 1, candidate_token: 'b', generation_token: 'b-generation', require_selected: true } });
    assert.equal(selection.isCollapsed, true);
    click(card(1).text, 377);
    click(card(1).text, 513);
    assert.equal(names().filter(name => name === 'replace').length, 1);
  }
});

test('copy-only gestures show an inline hint without copying or writing', () => {
  show('result', false);
  click(card(0).text, 100);
  click(card(0).text, 240);
  assert.deepEqual(names(), ['select_candidate']);
  assert.equal(root.firstElementChild.hint.hidden, false);
  click(card(0).copy, 400);
  assert.deepEqual(calls.at(-1), { surface_id: address, name: 'copy',
    args: { index: 0, candidate_token: 'a' } });
});

test('dragged, modified, synthetic, distant and expired clicks cannot complete a gesture', () => {
  const secondClicks = [
    [240, { movement: 13, word: true }],
    [240, { movement: 1, word: true }],
    [240, { hold: 520 }],
    [240, { shiftKey: true }],
    [240, { ctrlKey: true }],
    [240, { button: 2 }],
    [240, { pointerType: 'touch' }],
    [240, { isTrusted: false }],
    [240, { screenX: 110 }],
    [650, {}],
  ];
  for (const [time, props] of secondClicks) {
    show();
    click(card(0).text, 100);
    click(card(0).text, time, props);
    assert.ok(!names().includes('replace'), JSON.stringify(props));
    if (props.word) assert.equal(selection.isCollapsed, false);
  }
});

test('another candidate, keyboard selection, child Copy and focus loss stay independent', () => {
  show('review');
  click(card(0).text, 100);
  click(card(1).text, 220);
  assert.deepEqual(names(), ['select_candidate', 'select_candidate']);
  document.emit('keydown', { key: 'Tab', target: card(1), preventDefault() {} });
  root.emit('click', { isTrusted: true, button: 0, detail: 0, target: card(1) });
  click(card(1).text, 320);
  window.emit('blur');
  click(card(1).text, 440);
  click(card(1).copy, 550);
  assert.deepEqual(names(), ['select_candidate', 'select_candidate', 'select_candidate',
    'select_candidate', 'select_candidate', 'copy']);
});

test('an intervening version, next-model choice, edit or new address invalidates the first click', () => {
  for (const change of [
    () => update({ candidates: [{ ...model.candidates[0], candidate_token: 'new' }, model.candidates[1]] }),
    () => update({ candidates: [{ ...model.candidates[0], generation_token: 'new' }, model.candidates[1]] }),
    () => update({ candidates: [{ ...model.candidates[0], iteration: 'updating' }, model.candidates[1]] }),
    () => update({ editing: true }),
    () => message('surface.show', { id: 'result-new', type: 'result', view_model: model }),
  ]) {
    show();
    click(card(0).text, 100);
    change();
    click(card(0).text, 220);
    assert.ok(!names().includes('replace'));
  }
});

test('a ready single result with no list selection still uses its exact version', () => {
  showSingleResult();
  click(card(0).text, 100);
  assert.deepEqual(names(), []);
  click(card(0).text, 240);
  assert.deepEqual(calls[0], { surface_id: address, name: 'replace',
    args: { index: 0, candidate_token: 'a', generation_token: 'a-generation', require_selected: true } });
});

test('the verified second press prevents automatic single-result selection past the candidate', () => {
  showSingleResult();
  assert.equal(click(card(0).text, 100), false);
  Object.assign(selection, { anchorNode: card(0).text, focusNode: card(0).text });
  assert.equal(click(card(0).text, 333, {
    detail: 2, automaticWord: true, wordEnd: root.firstElementChild,
  }), true);
  assert.deepEqual(calls, [{ surface_id: address, name: 'replace',
    args: { index: 0, candidate_token: 'a', generation_token: 'a-generation', require_selected: true } }]);
});

test('single-result selection protection leaves unrelated input alone and rejects new cross-row selection', () => {
  for (const [prepare, props] of [
    [() => {}, { shiftKey: true }],
    [() => { selection.isCollapsed = false; }, {}],
    [() => document.emit('keydown', { key: 'Tab', target: card(0).text }), {}],
    [() => root.emit('wheel', {}), {}],
    [() => { model.candidates[0].generation_token = 'new'; }, {}],
  ]) {
    showSingleResult();
    click(card(0).text, 100);
    prepare();
    assert.equal(click(card(0).text, 333, { detail: 2, ...props }), false);
    assert.deepEqual(names(), []);
  }

  showSingleResult();
  click(card(0).text, 100);
  click(card(0).text, 333, { detail: 2, word: true, wordEnd: root.firstElementChild });
  assert.deepEqual(names(), []);
  assert.equal(selection.isCollapsed, false);

  showSingleResult();
  click(card(0).text, 100);
  click(card(0).text, 333, { detail: 2, automaticWord: true, movement: 1 });
  assert.deepEqual(names(), []);
});
