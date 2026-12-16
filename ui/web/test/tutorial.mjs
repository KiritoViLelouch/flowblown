import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { tutorialLessons } from '../src/additions/tutorial.js';

const model = {
  step: 0, viewed: [0], completed: [], offline: false, model_connected: false, manual: true,
  dot: true, capsule: true, voice: false, candidates: 1, history: false,
  shortcuts: { optimize: 'Win+Alt+O', capsule: '', reopen: '', settings: '' },
};
const kit = lang => ({ t: (en, zh) => lang === 'zh' ? zh : en });
const coverage = cards => cards.flatMap(card => card.checks.map(([key]) => key));

test('all practice checks match the progress contract in both languages', () => {
  const schema = JSON.parse(readFileSync(new URL('../../contract/views.schema.json', import.meta.url), 'utf-8')).$defs;
  for (const lang of ['en', 'zh']) {
    const cards = tutorialLessons(kit(lang), model);
    assert.equal(cards.length, schema.Tutorial.properties.step.maximum + 1);
    assert.deepEqual(coverage(cards).sort(), schema.TutorialEvent.enum.slice().sort());
    const settingPages = new Map(cards.flatMap(card => card.links));
    assert.equal(settingPages.get('general'), lang === 'zh' ? '通用' : 'General');
    assert.equal(settingPages.get('history'), lang === 'zh' ? '历史与高级' : 'History & Advanced');
  }
});

test('the guide reports registered keys and does not send the user to an unavailable draft', () => {
  const cards = tutorialLessons(kit('en'), { ...model, manual: false, dot: false, capsule: false });
  assert.match(cards[0].notes.join(' '), /Win\+Alt\+O/);
  assert.match(cards[0].notes.join(' '), /no saved key/);
  assert.match(cards[1].notes.join(' '), /unavailable/);
  assert.match(cards[5].notes.join(' '), /right-click dot is unavailable/);
  assert.equal(cards.flatMap(card => card.links).some(([page]) => page === 'draft'), false);
});
