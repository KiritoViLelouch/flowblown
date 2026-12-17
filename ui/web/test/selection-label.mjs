import test from 'node:test';
import assert from 'node:assert/strict';
import { bindClipboardRecovery, clarifyNoneTarget } from '../src/additions/result-data.js';

const kit = { t: (_en, zh) => zh };
function render(target, copy) {
  const label = { textContent: copy };
  const action = { textContent: target?.fail ? '重试' : '更换' };
  const row = { querySelector: key => key.includes('data-act') ? action : label };
  clarifyNoneTarget(kit, { querySelectorAll: () => [row] }, target);
  return [label.textContent, action.textContent];
}

test('a recaptured selection keeps the preview, app name and field warning', () => {
  const preview = '将替换 “活动简介” 于 测试编辑器。请核对长度限制。';
  assert.deepEqual(render({ fresh: '活动简介', app: '测试编辑器', limits_unknown: true }, preview),
    [preview, '更换']);
});

test('a copy-only result does not claim that there was no selection', () => {
  const [message, action] = render({ fail: true, app: '测试编辑器' }, '无法核实选区。');
  assert.doesNotMatch(message, /请先在原窗口选中文字/);
  assert.match(message, /核实|核对|验证|确认/);
  assert.match(action, /选区|选中/);
});

test('an unbound result still offers the selection step', () => {
  const [label] = render('none', '尚无目标');
  assert.match(label, /选中/);
});

test('clipboard recovery stays on the result and binds the retry to its exact version in both languages', () => {
  const card = { candidate_token: 'synthetic-version', generation_token: 'synthetic-generation' };
  const target = { app: 'Synthetic editor', writeback_reason: 'clipboard_unsupported', retry_replace: true };
  for (const english of [true, false]) {
    const status = { dataset: {}, setAttribute() {} };
    const recheck = {};
    const replace = { dataset: {} };
    const row = { querySelector: key => key.includes('data-act') ? recheck : status, classList: { add() {} } };
    const root = { querySelector: key => key === '.target' ? row : replace };
    bindClipboardRecovery({ t: (en, zh) => english ? en : zh }, root,
      { target, candidates: [card], can_replace: true }, true);
    assert.equal(status.dataset.writebackReason, 'clipboard_unsupported');
    assert.match(status.textContent, english ? /clipboard contents.*Save its contents before copying/ : /剪贴板.*复制候选前，请先保存/);
    assert.equal(recheck.textContent, english ? 'Recheck selection' : '重新核对选区');
    assert.equal(replace.textContent, english ? 'Retry replacement' : '重试替换');
    assert.deepEqual(JSON.parse(replace.dataset.args), { index: 0, ...card });
  }
});

test('changed clipboard after a possible write prompts an editor check without retry', () => {
  const status = { dataset: {}, setAttribute() {} };
  const replace = { dataset: {} };
  const row = { querySelector: () => status, classList: { add() {} } };
  bindClipboardRecovery(kit, { querySelector: key => key === '.target' ? row : replace },
    { target: { app: 'Synthetic editor', writeback_reason: 'clipboard_changed' }, can_replace: false });
  assert.match(status.textContent, /剪贴板.*手动粘贴前，请先检查编辑器/);
  assert.doesNotMatch(status.textContent, /无法核实字段选区/);
  assert.equal(replace.dataset.args, undefined);
});

test('a busy clipboard in review offers only the bound replacement retry', () => {
  const status = { dataset: {}, setAttribute() {} };
  const replace = { dataset: {} };
  const row = { querySelector: () => status, classList: { add() {} } };
  const card = { candidate_token: 'synthetic-version', generation_token: 'synthetic-generation' };
  bindClipboardRecovery(kit, { querySelector: key => key === '.target' ? row : replace },
    { target: { app: 'Synthetic editor', writeback_reason: 'clipboard_busy', retry_replace: true },
      candidates: [card], can_replace: true });
  assert.equal(status.dataset.writebackReason, 'clipboard_busy');
  assert.match(status.textContent, /剪贴板正被占用.*原选区重试/);
  assert.deepEqual(JSON.parse(replace.dataset.args), { index: 0, ...card });
});
