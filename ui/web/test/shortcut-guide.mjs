import assert from 'node:assert/strict';
import test from 'node:test';
import { shortcutGuide } from '../src/additions/shortcut-controls.js';

const guide = {
  token: '5'.repeat(32),
  shortcuts: { optimize: 'Win+Alt+X', capsule: 'Ctrl+Shift+Alt+P', reopen: 'Win+Alt+R', settings: 'Win+Alt+O' },
  states: { optimize: 'active', capsule: 'active', reopen: 'active', settings: 'active' },
  fallback: true,
  has_result: false,
  exit_ready: true,
};
const kit = chinese => ({ t: (en, zh) => chinese ? zh : en, I: () => '', kbd: keys => keys.join('+') });
const row = (html, action) => html.match(new RegExp(`<button[^>]*data-key="${action}"[^>]*>`))?.[0];

test('all five guide rows are native buttons with real shortcut guidance in both languages', () => {
  for (const chinese of [false, true]) {
    const html = shortcutGuide(kit(chinese), guide);
    for (const action of ['optimize', 'capsule', 'reopen', 'settings', 'quit']) {
      const button = row(html, action);
      assert.ok(button, `Missing button for ${action}`);
      assert.match(button, /data-act="shortcut_action"/);
      assert.match(button, new RegExp(guide.token));
      assert.equal(button.includes(' disabled'), action === 'reopen');
    }
    assert.match(html, /Win\+Alt\+X/);
    assert.match(html, /Ctrl\+Shift\+Alt\+P/);
    assert.match(html, chinese ? /备用键.*暂无结果/s : /Alternate.*No result/s);
    assert.match(html, chinese ? /按.*组合键/ : /press.*shortcut/i);
  }
});

test('conflicted, unbound and inactive rows explain why they are disabled', () => {
  const html = shortcutGuide(kit(false), { ...guide, exit_ready: false,
    states: { ...guide.states, optimize: 'in_use', capsule: 'unset', settings: 'inactive' } });
  for (const action of ['optimize', 'capsule', 'settings', 'quit']) {
    assert.match(row(html, action), / disabled/);
  }
  assert.match(html, /In use/);
  assert.match(html, /Unbound/);
  assert.match(html, /Inactive/);
});
