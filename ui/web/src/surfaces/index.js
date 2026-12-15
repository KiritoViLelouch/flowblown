import { confirm, notice } from '../additions/messages.js';
import { prediction } from '../additions/prediction.js';
import { createKit } from '../kit/index.js';
import { capsule } from './capsule.js';
import { gate } from './gate.js';
import { memory } from './memory.js';
import { menu } from './menu.js';
import { onboarding } from './onboarding.js';
import { result } from './result.js';
import { review } from './review.js';
import { settings } from './settings.js';
import { tab } from './tab.js';
import { toast } from './toast.js';

const renderers = { confirm, notice, prediction, capsule, gate, memory, menu, onboarding, result, review, settings, tab, toast };

/** Keyboard map a surface advertises: { enter: selector of the control, escape: intent }. */
export function surfaceKeys(type) {
  return Object.hasOwn(renderers, type) ? renderers[type].keys ?? null : null;
}

export function renderSurface(type, model, theme, lang) {
  if (!Object.hasOwn(renderers, type)) throw new Error('Unknown surface');
  const rendered = renderers[type](createKit(theme, lang), model);
  for (const ornament of rendered.querySelectorAll('.prop-tag, .chip.sim, .legend')) ornament.remove();
  // Data-free artboards keep the kit's sample headers. Never mix their scenario
  // or profile labels with a live draft, result (including errors), or review.
  if (model.live || model.original !== undefined || model.candidates || model.editing !== undefined) {
    for (const sample of rendered.querySelectorAll('.result-head .chip, .rwin-head .chip')) sample.remove();
  }
  for (const marker of rendered.querySelectorAll('.prop')) marker.classList.remove('prop');
  return rendered;
}
