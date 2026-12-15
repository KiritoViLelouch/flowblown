import { fragment } from './shared.js';
import { entry, wireCapsule } from '../additions/entry.js';

export function capsule(kit, model) {
  if (model.entry_side) return entry(kit, model, true);
  const root = fragment(kit.capsule({ ...model, settings: true }));
  wireCapsule(kit, root, model);
  return root;
}
