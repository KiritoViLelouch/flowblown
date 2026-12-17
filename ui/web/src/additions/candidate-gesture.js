const rowSelector = '[data-candidate-gesture]';
const controls = 'button, input, textarea, select, label, a[href], [contenteditable], [role="button"], [data-act], [data-model-menu-toggle]';

export function markCandidateGesture(row, kit, model, index) {
  const card = model.candidates?.[index];
  if (!row || card?.status !== 'ready' || !card.candidate_token || card.iteration === 'updating') return;
  row.dataset.candidateGesture = String(index);
  if (model.can_replace) row.title = kit.t('Double-click to replace with this candidate', '双击用此候选替换选区');
}

export function addCandidateCopyHint(footer, kit, model) {
  if (!footer || model.can_replace) return;
  const hint = document.createElement('span');
  hint.className = 't-caption fb-candidate-copy-hint';
  hint.dataset.candidateCopyOnly = '';
  hint.setAttribute('role', 'status');
  hint.textContent = kit.t('Click Copy to paste this candidate manually.', '请点击「复制」后手动粘贴此候选。');
  hint.hidden = !model.target?.fail;
  footer.prepend(hint);
}

const modified = event => event.altKey || event.ctrlKey || event.metaKey || event.shiftKey;
const mouse = event => event.isTrusted && event.isPrimary && event.pointerType === 'mouse' && !modified(event);
const near = (a, b, dx, dy) => Math.abs(a.screenX - b.screenX) <= dx && Math.abs(a.screenY - b.screenY) <= dy;
const same = (a, b) => a && b && a.id === b.id && a.mode === b.mode && a.canReplace === b.canReplace
  && a.index === b.index && a.token === b.token && a.generation === b.generation;

// Repainting a candidate removes the DOM node which received the first click.
// Pair two real mouse presses by logical identity instead of relying on dblclick.
export function listenForCandidateGesture(root, currentSurface, dispatch, copyHint) {
  const limits = globalThis.poDoubleClick ?? { time: 500, width: 8, height: 8 };
  let first, press, released, consumed, lastReplacement;
  function reset() {
    first = press = released = consumed = undefined;
  }

  function hit(target) {
    const surface = currentSurface();
    const row = target.closest?.(rowSelector);
    if (!row || !root.contains(row) || !['result', 'review'].includes(surface?.type) || surface.model.editing) return;
    const control = target.closest(controls);
    if (control && control !== row && row.contains(control)) return;
    const index = Number(row.dataset.candidateGesture);
    const card = surface.model.candidates?.[index];
    if (card?.status !== 'ready' || !card.candidate_token || card.iteration === 'updating') return;
    return { row, id: surface.id, mode: surface.model.mode, index, selected: surface.model.sel ?? 0,
      token: card.candidate_token, generation: card.generation_token, canReplace: surface.model.can_replace === true };
  }

  root.addEventListener('pointerdown', event => {
    const previous = first;
    reset();
    const candidate = hit(event.target);
    if (!candidate || !mouse(event) || event.button !== 0 || event.buttons !== 1 || !document.getSelection()?.isCollapsed) return;
    const scale = window.devicePixelRatio;
    const pair = same(previous?.candidate, candidate)
      && event.timeStamp - previous.event.timeStamp <= limits.time
      && near(previous.event, event, limits.width / (2 * scale), limits.height / (2 * scale));
    press = { candidate, event, previous: pair ? previous.candidate : undefined };
  });

  root.addEventListener('mousedown', event => {
    // Chromium can extend a double-click word selection beyond the single-result text.
    // Cancel that default only for the mouse event associated with the validated second press.
    if (!press?.previous || currentSurface()?.type !== 'result' || !press.candidate.row.matches('.rtext')
        || !event.isTrusted || event.detail !== 2 || event.button !== 0 || event.buttons !== 1 || modified(event)
        || event.timeStamp !== press.event.timeStamp || event.target !== press.event.target
        || !document.getSelection()?.isCollapsed || !same(press.candidate, hit(event.target))) return;
    event.preventDefault();
    press.preventedWordSelection = true;
  });

  document.addEventListener('pointermove', event => {
    if (!press || event.pointerId !== press.event.pointerId) return;
    if (!mouse(event) || event.buttons !== 1 || !near(press.event, event, 2, 2)) press = undefined;
    else if (!near(press.event, event, 0, 0)) press.moved = true;
  }, true);

  root.addEventListener('pointerup', event => {
    const down = press;
    press = undefined;
    const candidate = hit(event.target);
    if (!down || !same(down.candidate, candidate) || !mouse(event) || event.pointerId !== down.event.pointerId
        || event.button !== 0 || event.buttons !== 0 || !near(down.event, event, 2, 2)
        || event.timeStamp - down.event.timeStamp > limits.time) return;
    const selection = document.getSelection();
    if (!down.previous) {
      if (selection?.isCollapsed) released = down;
      return;
    }
    // The first click already selected this row. Its acknowledgement may still be in flight.
    if (candidate.selected !== candidate.index && candidate.selected !== down.previous.selected) return;
    if (!selection) return;
    if ((down.preventedWordSelection || !selection.isCollapsed) && (down.moved || !near(down.event, event, 0, 0))) return;
    if (!selection.isCollapsed && (!candidate.row.contains(selection.anchorNode)
        || !candidate.row.contains(selection.focusNode))) return;
    // Chromium may select a word on the second press. Real drags have already been rejected.
    if (!selection.isCollapsed) selection.removeAllRanges();
    consumed = true;
    const args = { index: candidate.index, candidate_token: candidate.token };
    if (!candidate.canReplace) copyHint(args);
    else if (lastReplacement?.id !== candidate.id || event.timeStamp - lastReplacement.at > limits.time) {
      lastReplacement = { id: candidate.id, at: event.timeStamp };
      dispatch('replace', { ...args, generation_token: candidate.generation, require_selected: true });
    }
  });

  for (const event of ['pointercancel', 'dragstart', 'contextmenu', 'wheel']) root.addEventListener(event, reset);
  document.addEventListener('keydown', reset, true);
  window.addEventListener('blur', reset);

  return event => {
    if (consumed && event.isTrusted && event.detail > 0) {
      reset();
      return true;
    }
    const down = released;
    reset();
    if (down && event.isTrusted && event.detail > 0 && event.button === 0 && !modified(event)
        && same(down.candidate, hit(event.target)) && document.getSelection()?.isCollapsed) first = down;
    return false;
  };
}
