
import { escape, fragment } from '../surfaces/shared.js';
import { recordingControls, wireVoiceStatus } from './manual-draft.js';
import { clipboardReason } from './result-data.js';

const active = new Set(['opening', 'recording', 'transcribing', 'installing', 'sending']);

export function mountCandidateVoice(kit, mount, anchor, model, review = false) {
  const voice = model.candidate_voice;
  if (!voice || !mount || !anchor) return;
  const { t, I } = kit;
  const candidate = model.candidates[voice.binding.index];
  const destination = candidate.next_model ?? candidate.model;
  const title = model.available_models?.find(entry => entry.id === destination)?.title ?? destination;
  const voiceLabel = t('Voice supplement', '语音补充');
  const button = (command, label, style, css = '', attrs = '') =>
    `<button type="button" class="btn ${style} sm ${css}" data-act="candidate_voice" data-voice-command="${command}"
      data-args="${escape(JSON.stringify({ ...voice.binding, command }))}" ${attrs}>${label}</button>`;
  const toggle = fragment(button(voice.open ? 'close' : 'open',
    I('mic') + voiceLabel, 'ghost', 'fb-result-voice-toggle',
    `aria-expanded="${voice.open}"${voice.open ? ' aria-controls="fb-candidate-voice"' : ''}`));
  anchor.before(toggle);
  if (review) anchor.hidden = voice.open;
  if (!voice.open) return;

  const state = voice.state;
  const hasTranscript = Boolean(voice.transcript);
  const transferring = voice.append_status === 'appending';
  const canUse = hasTranscript && voice.can_start && !active.has(state) && !transferring;
  const canSend = canUse && [...voice.transcript].length <= 4000;
  const hasBoundary = Boolean(voice.append_original && voice.append_suffix);
  const recorder = (command, label, style, css) =>
    button(command, label, canUse && command === 'start' ? 'ghost' : style, css);
  const controls = state === 'unavailable'
    ? button('draft', t('Open voice draft', '打开语音草稿'), 'secondary') : state === 'sending'
    || transferring ? '' : recordingControls(kit, state, recorder, hasTranscript ? t('Record again', '重新录音') : undefined);
  const actions = canUse ?
    (voice.append_status === 'ready' && hasBoundary ? button('append', t('Confirm append', '确认追加'), 'primary') : '') +
    button('copy_transcript', t('Copy transcript', '复制转写'), 'secondary') + controls : '';
  const modelFeedback = canSend ? `<div class="fb-candidate-voice-model">
    <p class="t-caption fb-candidate-voice-note">${t('Send as candidate feedback to', '作为候选修改要求发送给')} <strong>${escape(title)}</strong></p>
    <div class="fb-candidate-voice-controls">${button('send', t('Send & refine', '发送并调整'), 'secondary', '', review ? 'data-fields' : '')}
    ${button('edit', t('Edit in feedback box', '在反馈框编辑'), 'ghost', '', review ? 'data-fields' : '')}</div></div>` : '';
  const appendMessage = {
    ready: [t('Review and append to the end of the original selection.', '核对后追加到原选区末尾。'), 'ok'],
    no_target: [t('No verified original selection. You can copy the transcript.', '没有可核验的原选区，可复制转写。'), ''],
    detached: [t('The original editor or selection could not be verified. Copy the transcript to use it.', '无法核验原编辑器或选区，可复制转写。'), 'error'],
    appending: [t('Appending to the original selection…', '正在追加到原选区末尾…'), 'busy'],
    capacity: [voice.transcript_limited ? t('The transcript is too long to preview in full. You can copy all of it.', '转写太长，预览仅显示开头，可复制全文。') : t('The field is too full to append. You can copy the transcript.', '超过编辑框容量，可复制转写。'), 'error'],
    not_written: [t('The editor did not accept the text. You can copy the transcript.', '编辑器未接收转写，可复制转写。'), 'error'],
    unconfirmed: [t('Could not verify the append. Check the editor before using the transcript again.', '无法确认追加结果。再次使用转写前，请先检查原编辑器。'), 'error'],
    unconfirmed_clipboard: [t('Could not verify the paste. Check the editor before trying again. The clipboard may still contain the transcript.', '无法确认粘贴结果。请先检查原编辑器，剪贴板可能仍暂存着转写。'), 'error'],
    clipboard_unavailable: [
      clipboardReason(kit, voice.writeback_reason) + ' ' + t('You can copy the transcript to paste manually.', '可复制转写后手动粘贴。'),
      'error'],
  }[voice.append_status];
  const message = (canUse || transferring ? appendMessage : undefined) ?? {
    ready: [t('Transcript ready.', '转写已就绪。'), 'ok'],
    unavailable: [t('Select a ready candidate, or open a voice draft to start from speech.', '可选中已就绪的候选，或打开语音草稿直接起稿。'), ''],
    sending: [t('Updating this candidate…', '正在调整此条候选…'), 'busy'],
    uninstalled: [t('Install the optional offline voice pack to record here.', '安装可选的离线语音包后，即可在这里录音。'), ''],
    full: [t('Candidate feedback can be up to 4,000 characters.', '候选修改要求最多 4000 字。'), 'error'],
  }[state];
  const copyMessage = { copied: t('Transcript copied.', '已复制转写。'),
    copy_failed: t('Could not copy. The transcript is still here.', '复制失败，转写仍在。') }[voice.copy_status];
  const panel = fragment(`<section id="fb-candidate-voice" class="fb-candidate-voice" aria-label="${voiceLabel}">
    <p class="t-caption fb-candidate-voice-note">${t('Transcribed on this PC. Appending stays local.', '在本机转写，追加不发送给模型。')}</p>
    ${canUse ? '' : `<div class="fb-candidate-voice-controls">${controls}</div>`}
    <div class="t-caption fb-draft-voice-status fb-candidate-voice-status" data-state="${transferring ? 'appending' : state}" role="status" aria-live="polite"></div>
    ${hasBoundary ? `<div class="fb-candidate-voice-transcript" aria-label="${t('Insertion preview', '追加位置预览')}"><span aria-label="${t('End of original selection', '原选区末尾')}">${escape(voice.append_original)}</span><mark aria-label="${t('Text to append', '将追加的文字')}">${escape(voice.append_suffix)}</mark></div>` :
      hasTranscript ? `<div class="fb-candidate-voice-transcript" aria-label="${t('Transcript', '转写文字')}"></div>` : ''}
    ${canUse ? `<div class="fb-candidate-voice-controls">${actions}</div>` : ''}
    ${copyMessage ? `<p class="t-caption fb-candidate-voice-note" role="status">${copyMessage}</p>` : ''}
    ${modelFeedback}
    </section>`);
  const status = panel.querySelector('.fb-candidate-voice-status');
  wireVoiceStatus(kit, status, state, message);
  const transcript = panel.querySelector('.fb-candidate-voice-transcript');
  if (transcript && hasBoundary) {
    requestAnimationFrame(() => {
      const suffix = transcript.querySelector?.('mark');
      if (suffix?.isConnected) transcript.scrollTop = Math.max(0, suffix.offsetTop - 28);
    });
  } else if (transcript) transcript.textContent = voice.transcript;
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
