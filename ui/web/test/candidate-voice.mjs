
import assert from 'node:assert/strict';
import test from 'node:test';
import { mountCandidateVoice } from '../src/additions/candidate-voice.js';
import { draftPage } from '../src/additions/manual-draft.js';

const kit = { t: (en, zh) => zh, I: () => '' };
const identity = { index: 0, candidate_token: 'session:slot:version', generation_token: 'attempt', token: 'voice' };
const view = state => ({
  candidates: [{ model: 'provider:a', next_model: 'provider:b' }],
  available_models: [{ id: 'provider:b', title: 'Selected model' }],
  candidate_voice: { binding: identity, open: true, can_start: true, state },
});

function render(model, review = false) {
  let toggle, panel;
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
  const anchor = { before: element => { toggle = element; }, after: element => { toggle = element; } };
  mountCandidateVoice(kit, mount, anchor, model, review);
  return { toggle: toggle.html, panel: panel?.html, status, transcript };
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
