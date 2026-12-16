import assert from 'node:assert/strict';
import test from 'node:test';
import { memory, privacy } from '../src/additions/data-controls.js';

const kit = chinese => ({ t: (en, zh) => chinese ? zh : en, chip: label => `<span>${label}</span>` });
const portrait = {
  policy: { portrait_learn: true, portrait_drafts: true, portrait_apply: true },
  source_revoked: false,
  samples: 3,
  sources: { draft: 3 },
  habits: [{ key: 'concise', count: 3, state: 'approved', sources: { draft: 3 } }],
  notes: {},
  latest: '2026-12-17',
};
const view = overrides => ({ state: 'prefs', local: false, scopes: [], portrait: { ...portrait, ...overrides } });

test('an active portrait does not look disabled when older rule learning is off', () => {
  for (const chinese of [false, true]) {
    const html = memory(kit(chinese), view());
    assert.doesNotMatch(html, /本地学习已关闭|Local learning off/);
    assert.match(html, chinese ? /规则学习已关闭/ : /Rule learning is off/);
    assert.match(html, chinese ? /画像学习 · 已开启/ : /Portrait learning · On/);
    assert.match(html, chinese ? /应用已确认风格 · 已开启/ : /Apply approved styles · On/);
    assert.match(html, chinese ? /3 份独立样本/ : /3 independent samples/);
  }
});

test('portrait learning and application report separate settings and a revoked source reports both paused', () => {
  for (const chinese of [false, true]) {
    const pausedLearning = memory(kit(chinese), view({ policy: { ...portrait.policy, portrait_learn: false } }));
    assert.match(pausedLearning, chinese ? /画像学习 · 已关闭/ : /Portrait learning · Off/);
    assert.match(pausedLearning, chinese ? /应用已确认风格 · 已开启/ : /Apply approved styles · On/);
    const pausedApplication = memory(kit(chinese), view({ policy: { ...portrait.policy, portrait_apply: false } }));
    assert.match(pausedApplication, chinese ? /画像学习 · 已开启/ : /Portrait learning · On/);
    assert.match(pausedApplication, chinese ? /应用已确认风格 · 已关闭/ : /Apply approved styles · Off/);
    const revoked = memory(kit(chinese), view({ source_revoked: true }));
    assert.match(revoked, chinese ? /画像学习 · 已暂停/ : /Portrait learning · Paused/);
    assert.match(revoked, chinese ? /应用已确认风格 · 已暂停/ : /Apply approved styles · Paused/);
  }
});

test('memory discloses provider sharing and privacy directs users to the separate controls', () => {
  for (const chinese of [false, true]) {
    const html = memory(kit(chinese), view());
    assert.match(html, chinese ? /每次请求最多向模型供应商发送三条已确认的风格提示/ : /send up to three approved style instructions with each request to the model provider/);
    assert.match(html, chinese ? /自述和样本依据保留在本机/ : /Your self-description and sample evidence stay on this PC/);
    const settings = privacy(kit(chinese), { privacy: { policy: {}, cloud: {}, sources: [], choices: [] } });
    assert.match(settings, chinese ? /画像学习与应用请在记忆中心单独管理/ : /Manage portrait learning and application separately in Memory Center/);
  }
});
