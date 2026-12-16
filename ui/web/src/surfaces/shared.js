const escapeMap = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const escape = value => String(value ?? '').replace(/[&<>"']/g, c => escapeMap[c]);

export function fragment(html) {
  const template = document.createElement('template');
  template.innerHTML = html;
  return template.content;
}

export function action(root, selector, name, args = {}) {
  for (const element of root.querySelectorAll(selector)) {
    element.dataset.act = name;
    if (Object.keys(args).length) element.dataset.args = JSON.stringify(args);
  }
}

export function targetOf(target) {
  if (!target || target === 'none') return 'none';
  return { app: escape(target.app), fail: target.fail, fresh: escape(target.fresh), limits_unknown: target.limits_unknown };
}

export function displayCandidates(kit, model) {
  if (model.original !== undefined) kit.D.original = escape(model.original);
  if (model.candidates) {
    kit.D.cands = model.candidates.map(candidate => ({
      text: escape(candidate.text), a: candidate.style, v: candidate.detail, model: escape(candidate.model),
    }));
  }
}
