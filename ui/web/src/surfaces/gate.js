import { action, escape, fragment } from './shared.js';

export function gate(kit, { app, draft, width }) {
  const root = fragment(kit.clipGate({ app: escape(app), width, marks: false }));
  if (draft !== undefined) {
    const preview = root.querySelector('.gate-text');
    const caption = preview.querySelector('.t-caption');
    preview.firstChild.nodeValue = draft;
    const length = [...draft].length;
    caption.textContent = kit.t(`${length} characters · from clipboard`, `${length} 个字符 · 来自剪贴板`);
  }
  action(root, '[data-act="gate-send"]', 'gate_send');
  action(root, '[data-act="retry-copy"]', 'gate_retry');
  action(root, '[data-act="gate-cancel"], .icon-btn', 'dismiss');
  return root;
}
