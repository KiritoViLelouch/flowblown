import test from 'node:test';
import assert from 'node:assert/strict';
import { clarifyNoneTarget } from '../src/additions/result-data.js';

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
