
import assert from 'node:assert/strict';
import test from 'node:test';
import * as candidateVoice from '../src/additions/candidate-voice.js';
import { draftPage } from '../src/additions/manual-draft.js';

const kit = { t: (en, zh) => zh, I: () => '' };
const identity = { index: 0, candidate_token: 'session:slot:version', generation_token: 'attempt', token: 'voice' };
const view = state => ({
  candidates: [{ model: 'provider:a', next_model: 'provider:b' }],
  available_models: [{ id: 'provider:b', title: 'Selected model' }],
  candidate_voice: { binding: identity, open: true, can_start: true, state },
});

function render(model, review = false) {
  let toggle, panel, togglePlacement;
  const status = { dataset: {}, prepend() {}, ownerDocument: {
    createElement: () => ({ setAttribute() {}, isConnected: false }),
  } };
  const transcript = {};
  globalThis.requestAnimationFrame = () => {};
  globalThis.document = {
    createElement: () => ({
      set innerHTML(html) {
        this.content = { html, querySelector: selector =>
          selector.includes('status') ? status : html.includes('fb-candidate-voice-transcript') ? transcript : null };
      },
    }),
  };
  const mount = { after: element => { panel = element; }, append: element => { panel = element; } };
  const locate = place => element => { toggle = element; togglePlacement = place; };
  const anchor = { before: locate('before'), after: locate('after') };
  candidateVoice.mountCandidateVoice(kit, mount, anchor, model, review);
  return { toggle: toggle.html, togglePlacement, panel: panel?.html, status, transcript };
}

function button(html, command) {
  return html.match(new RegExp(`<button[^>]*data-voice-command="${command}"[^>]*>`))?.[0];
}

test('compact speech action binds exact slot, version, generation and UI token', () => {
  const model = view('ready');
  model.candidate_voice.transcript = '<script>synthetic only</script>';
  const result = render(model);
  assert.match(result.toggle, /aria-expanded="true"/);
  assert.match(result.toggle, /语音补充/);
  assert.match(result.panel, /在本机转写/);
  assert.match(result.panel, /Selected model/);
  assert.doesNotMatch(result.panel, /<script>|<textarea/);
  assert.equal(result.transcript.textContent, model.candidate_voice.transcript);
  const send = button(result.panel, 'send');
  assert.match(send, /data-act="candidate_voice"/);
  const args = send.match(/data-args="([^"]+)"/)[1].replaceAll('&quot;', '"');
  assert.deepEqual(JSON.parse(args), { ...identity, command: 'send' });
  assert.doesNotMatch(send, /data-fields/);
  assert.ok(button(result.panel, 'edit'));
});

test('review edit/send capture the existing form and recording never exposes either send path', () => {
  const model = view('ready');
  model.candidate_voice.transcript = 'Spoken requirement.';
  const ready = render(model, true);
  for (const command of ['send', 'edit']) assert.match(button(ready.panel, command), /data-fields/);
  const recording = render(view('recording'), true);
  assert.ok(button(recording.panel, 'stop'));
  assert.ok(button(recording.panel, 'cancel'));
  assert.doesNotMatch(recording.panel, /data-voice-command="(send|edit)"/);
  const unavailable = render(view('unavailable'));
  assert.ok(button(unavailable.panel, 'draft'));
  assert.doesNotMatch(unavailable.panel, /data-voice-command="(start|send)"/);
  const uninstalled = render(view('uninstalled'));
  assert.ok(button(uninstalled.panel, 'install'));
  assert.match(uninstalled.status.textContent, /离线语音包/);
});

test('the existing manual draft still posts its own real recording action', () => {
  const page = draftPage(kit, { voice_state: 'recording', manual_token: 'draft' });
  assert.match(page, /class="btn secondary sm fb-voice-stop" data-act="voice_input"/);
  assert.match(page, /&quot;command&quot;:&quot;stop&quot;,&quot;token&quot;:&quot;draft&quot;/);
  assert.match(page, /停止并转写/);
});

test('review puts local confirmation after the exact boundary and keeps model feedback separate', () => {
  const model = view('ready');
  Object.assign(model.candidate_voice, { transcript: 'Spoken requirement.', append_status: 'ready',
    append_original: 'End of <original>.', append_suffix: ' Spoken requirement.' });
  const review = render(model, true);
  assert.equal(review.togglePlacement, 'before');
  assert.match(review.panel, /End of &lt;original&gt;.<\/span><mark[^>]*> Spoken requirement.<\/mark>/);
  assert.match(review.panel, /fb-candidate-voice-transcript[\s\S]*data-voice-command="append"[\s\S]*data-voice-command="copy_transcript"[\s\S]*作为候选修改要求发送给[\s\S]*data-voice-command="send"/);
  assert.doesNotMatch(button(review.panel, 'append'), /data-fields/);
  assert.match(button(review.panel, 'append'), /btn primary/);
  assert.doesNotMatch(button(review.panel, 'send'), /btn primary/);
});

test('a detached or manual recording offers recovery without exposing confirmation', () => {
  for (const append_status of ['no_target', 'detached', 'capacity', 'unconfirmed']) {
    const model = view('ready');
    Object.assign(model.candidate_voice, { transcript: 'Spoken requirement.', append_status });
    const result = render(model);
    assert.ok(button(result.panel, 'copy_transcript'));
    assert.ok(button(result.panel, 'send'));
    assert.equal(button(result.panel, 'append'), undefined);
  }
});

test('a clipboard refusal names the clipboard problem and keeps explicit Copy transcript', () => {
  const model = view('ready');
  Object.assign(model.candidate_voice, { transcript: 'Synthetic follow-up.', append_status: 'clipboard_unavailable',
    writeback_reason: 'clipboard_busy' });
  const { panel, status } = render(model);
  assert.match(status.textContent, /剪贴板正被占用.*手动粘贴/);
  assert.ok(button(panel, 'copy_transcript'));
  assert.equal(button(panel, 'append'), undefined);
});

test('advancing review voice states reveal the panel in its own column without repeat scrolling', () => {
  const main = {
    scrollTop: 110, clientTop: 0, clientHeight: 240,
    getBoundingClientRect: () => ({ top: 50 }),
  };
  const status = { dataset: { state: 'recording' } };
  const panel = {
    closest: () => main,
    querySelector: () => status,
    getBoundingClientRect: () => ({ top: 250, bottom: 330, height: 80 }),
  };
  const root = { querySelector: () => panel };

  candidateVoice.revealReviewVoice(root, 'opening');
  assert.equal(main.scrollTop, 158);
  candidateVoice.revealReviewVoice(root, 'recording');
  assert.equal(main.scrollTop, 158);

  status.dataset.state = 'ready';
  panel.getBoundingClientRect = () => ({ top: 240, bottom: 450, height: 210 });
  candidateVoice.revealReviewVoice(root, 'transcribing');
  assert.equal(main.scrollTop, 326);

  const entry = { closest: () => main, getBoundingClientRect: () => ({ top: -20, bottom: 75, height: 95 }) };
  candidateVoice.revealReviewFeedback(entry);
  assert.equal(main.scrollTop, 248);
});
