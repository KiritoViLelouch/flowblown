import assert from 'node:assert/strict';
import test from 'node:test';
import { impressionRows, memory } from '../src/additions/data-controls.js';

const kit = chinese => ({ t: (en, zh) => chinese ? zh : en, chip: text => text });
const portrait = {
  policy: { portrait_learn: false, portrait_drafts: false, portrait_apply: true },
  notes: {}, habits: [], samples: 0, sources: {},
  context: 'Writing · Local project', revision: 2,
  impressions: [{
    id: 'synthetic-identity', field: 'identity', text: 'Facilitates reading groups.',
    sources: { chatgpt: '2026-12-17T08:01:00+00:00' }, confirmed: false, paused: false, style: '',
  }, {
    id: 'synthetic-style', field: 'style', text: 'Uses concise <example> wording.',
    sources: { claude: '2026-12-17T08:02:33+00:00' }, confirmed: true, paused: false, style: 'concise',
  }],
};
const view = stage => ({ state: 'prefs', scopes: [], portrait, portrait_import: stage });

test('the main Memory Center shows the entry and labels provenance and confirmation separately', () => {
  for (const chinese of [true, false]) {
    const html = memory(kit(chinese), view());
    assert.match(html, /data-act="portrait_import_open"/);
    assert.match(html, chinese ? /从 ChatGPT \/ Claude 导入印象/ : /Import impressions from ChatGPT \/ Claude/);
    assert.match(html, chinese ? /AI 印象，可能有偏差/ : /AI impression, may be inaccurate/);
    assert.match(html, chinese ? /本人确认属实/ : /Confirmed by you/);
    assert.match(html, /ChatGPT · 2026-12-17 08:01 UTC/);
    assert.match(html, /Claude · 2026-12-17 08:02 UTC/);
    assert.match(html, /Uses concise &lt;example&gt; wording/);
    assert.doesNotMatch(html, /<example>/);
    assert.match(html, /data-act="portrait_impression"[^>]+&quot;operation&quot;:&quot;adopt&quot;/);
  }
});

test('paste and review are progressive, actionable and escaped', () => {
  const paste = memory(kit(false), view({
    stage: 'paste', token: 'token', prompts: { chatgpt: 'Question <a>', claude: 'Question <b>' },
  }));
  assert.match(paste, /data-portrait-import="paste"/);
  assert.match(paste, /class="fb-impression-providers"/);
  assert.match(paste, /Copy question for ChatGPT/);
  assert.match(paste, /Copy question for Claude/);
  assert.match(paste, /<summary>Read the question for ChatGPT<\/summary>/);
  assert.match(paste, /<summary>Read the question for Claude<\/summary>/);
  assert.match(paste, /Question &lt;a&gt;/);
  assert.match(paste, /Question &lt;b&gt;/);
  assert.match(paste, /data-act="portrait_import_preview"/);
  assert.doesNotMatch(paste, /data-act="portrait_import_save"/);
  const review = memory(kit(false), view({
    stage: 'review', token: 'token2', source: 'claude', blocked: 2,
    rows: [{ id: '1', field: 'style', text: 'Literal </textarea> sample' }],
  }));
  assert.match(review, /Claude · Edit/);
  assert.match(review, /2 lines were excluded/);
  assert.match(review, /data-impression-preview="1"/);
  assert.match(review, /data-impression-include/);
  assert.match(review, /data-impression-remove/);
  assert.match(review, /Literal &lt;\/textarea&gt; sample/);
  assert.match(review, /data-act="portrait_import_save"/);
  assert.doesNotMatch(review, /class="fb-impression-providers"/);
  assert.doesNotMatch(review, /data-act="portrait_import_preview"/);
});

test('saving collects only included IDs and their current edited values', () => {
  const row = (id, checked, text, field) => ({
    dataset: { impressionPreview: id },
    querySelector: selector => ({
      '[data-impression-include]': { checked },
      '[name=text]': { value: text },
      '[name=field]': { value: field },
    }[selector]),
  });
  const review = { querySelectorAll: () => [row('1', false, 'Excluded', 'identity'), row('2', true, 'Corrected', 'goal')] };
  assert.deepEqual(impressionRows(review), [{ id: '2', text: 'Corrected', field: 'goal' }]);
});
