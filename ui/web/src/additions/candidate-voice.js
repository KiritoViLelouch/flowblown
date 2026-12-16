
import { escape, fragment } from '../surfaces/shared.js';
import { recordingControls, wireVoiceStatus } from './manual-draft.js';

const active = new Set(['opening', 'recording', 'transcribing', 'installing', 'sending']);

export function mountCandidateVoice(kit, mount, anchor, model, review = false) {
  const voice = model.candidate_voice;
  if (!voice || !mount || !anchor) return;
  const { t, I } = kit;
  const candidate = model.candidates[voice.binding.index];
  const destination = candidate.next_model ?? candidate.model;
  const title = model.available_models?.find(entry => entry.id === destination)?.title ?? destination;
  const button = (command, label, style, css = '', attrs = '') =>
    `<button type="button" class="btn ${style} sm ${css}" data-act="candidate_voice" data-voice-command="${command}"
      data-args="${escape(JSON.stringify({ ...voice.binding, command }))}" ${attrs}>${label}</button>`;
  const toggle = fragment(button(voice.open ? 'close' : 'open',
    I('mic') + t('Voice feedback', '语音补充'), 'ghost', 'fb-result-voice-toggle',
    `aria-expanded="${voice.open}"${voice.open ? ' aria-controls="fb-candidate-voice"' : ''}`));
  anchor.before(toggle);
  if (review) anchor.hidden = voice.open;
  if (!voice.open) return;

  const state = voice.state;
  const hasTranscript = Boolean(voice.transcript);
  const canUse = hasTranscript && voice.can_start && !active.has(state) && [...voice.transcript].length <= 4000;
  const groupActions = review && canUse;
  const recorder = (command, label, style, css) =>
    button(command, label, groupActions && command === 'start' ? 'ghost' : style, css);
  const controls = state === 'unavailable'
    ? button('draft', t('Open voice draft', '打开语音草稿'), 'secondary') : state === 'sending'
    ? '' : recordingControls(kit, state, recorder, hasTranscript ? t('Record again', '重新录音') : undefined);
  const actions = canUse ? button('send', t('Send & refine', '发送并调整'), 'primary', '', review ? 'data-fields' : '') +
    button('edit', review ? t('Add to feedback', '插入反馈框') : t('Edit transcript', '编辑转写'),
      'secondary', '', review ? 'data-fields' : '') : '';
  const message = {
    ready: [t('Transcript ready.', '转写已就绪。'), 'ok'],
    unavailable: [t('Select a ready candidate, or open a voice draft to start from speech.', '可选中已就绪的候选，或打开语音草稿直接起稿。'), ''],
    sending: [t('Updating this candidate…', '正在调整此条候选…'), 'busy'],
    uninstalled: [t('Install the optional offline voice pack to record here.', '安装可选的离线语音包后，即可在这里录音。'), ''],
    full: [t('Feedback can be up to 4,000 characters. Shorten typed feedback or record a shorter segment.', '修改要求最多 4000 字。可缩短手打内容，或录一段更短的语音。'), 'error'],
  }[state];
  const panel = fragment(`<section id="fb-candidate-voice" class="fb-candidate-voice" aria-label="${t('Voice feedback', '语音补充')}">
    <p class="t-caption fb-candidate-voice-note">${t('Transcribed on this PC. Confirm to send the text to the selected model as feedback for this candidate.', '在本机转写，确认后把文字作为本条修改要求发送给所选模型。')}
      ${state === 'unavailable' ? '' : `<strong>${escape(title)}</strong>`}</p>
    ${groupActions ? '' : `<div class="fb-candidate-voice-controls">${controls}</div>`}
    <div class="t-caption fb-draft-voice-status fb-candidate-voice-status" data-state="${state}" role="status" aria-live="polite"></div>
    ${hasTranscript ? `<div class="fb-candidate-voice-transcript" aria-label="${t('Transcript', '转写文字')}"></div>` : ''}
    ${canUse ? `<div class="fb-candidate-voice-controls">${actions}${groupActions ? controls : ''}</div>` : ''}
    </section>`);
  const status = panel.querySelector('.fb-candidate-voice-status');
  wireVoiceStatus(kit, status, state, message);
  const transcript = panel.querySelector('.fb-candidate-voice-transcript');
  if (transcript) transcript.textContent = voice.transcript;
  if (review) mount.append(panel);
  else mount.after(panel);
}

export function revealReviewVoice(root, previousState) {
  const panel = root.querySelector('.rwin.po-live .fb-candidate-voice');
  const state = panel?.querySelector('.fb-candidate-voice-status').dataset.state;
  if (state && state !== previousState) revealReviewFeedback(panel);
}

// Move only the review column. When space is limited, favor the bottom
// of the block, where the confirmation and editing controls live.
export function revealReviewFeedback(block) {
  const main = block?.closest('.rwin.po-live .main');
  if (!main) return;
  const bounds = block.getBoundingClientRect();
  const margin = 8;
  const top = main.getBoundingClientRect().top + main.clientTop;
  const above = bounds.top - top - margin;
  const below = bounds.bottom - (top + main.clientHeight) + margin;
  if (below > 0 || bounds.height + margin * 2 > main.clientHeight) main.scrollTop += below;
  else if (above < 0) main.scrollTop += above;
}
