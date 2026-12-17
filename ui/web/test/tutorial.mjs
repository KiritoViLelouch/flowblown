import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { tutorialDirectory, tutorialLessons } from '../src/additions/tutorial.js';

const model = {
  step: 0, viewed: [0], completed: [], offline: false, model_connected: false, manual: true,
  dot: true, capsule: true, voice: false, candidates: 1, history: false,
  shortcuts: { optimize: 'Win+Alt+O', capsule: '', reopen: '', settings: '' },
};
const kit = lang => ({ t: (en, zh) => lang === 'zh' ? zh : en, I: name => `<i>${name}</i>` });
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

test('directory offers every independent topic and distinguishes reading from action completion', () => {
  const english = kit('en');
  const current = { ...model, viewed: [0, 10], completed: ['voice_append'] };
  const lessons = tutorialLessons(english, current);
  const markup = tutorialDirectory(english, current, lessons);
  assert.equal((markup.match(/data-tutorial-topic=/g) ?? []).length, 11);
  assert.match(markup, /data-tutorial-topic="0" data-tutorial-state="read"/);
  assert.match(markup, /data-tutorial-topic="9" data-tutorial-state="started"/);
  assert.match(markup, /data-tutorial-topic="10" data-tutorial-state="read"/);
  assert.match(markup, /data-tutorial-topic="10"[\s\S]*0\/2 actions complete/);
  assert.match(markup, /Sending may incur charges/);
  for (const lesson of lessons) assert.ok(lesson.title && lesson.summary);
  assert.match(lessons[9].steps.join(' '), /Confirm append.+Send & refine/);
  assert.match(lessons[10].steps.join(' '), /Preview impressions.+Save selected to this PC/);
});
