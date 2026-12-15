// Original FlowBlown lettering, distributed as part of the MIT-licensed UI.
// Draw each repeated glyph from the same outline. No font download or OS install.
import { product } from '../product.js';

const stem = 'M0 2h4v20H0z';
const bowl = 'M8 6a8.15 8.15 0 1 0 .001 16.3A8.15 8.15 0 1 0 8 6Zm0 3.7a4.15 4.45 0 1 1-.001 8.9A4.15 4.45 0 1 1 8 9.7Z';
const wave = 'M0 6.5h4.2l2.55 9.7 3.1-9.7h3.2l3.1 9.7 2.55-9.7H23L18.1 22h-3.75l-2.9-9.2L8.55 22H4.8Z';
const glyphs = [
  [1, 'M0 2H18L15 6.2H4.8V10H15l-2.8 4H4.8v8H0Z', true],
  [20, stem], [26.3, bowl], [43, wave],
  [68.4, 'M0 2H9.7C17 2 19 8.3 14 11.4 20 13.6 18.2 22 10 22H0V14l3-4H0ZM4.7 6v4h4.5C13 10 13 6 9.2 6ZM4.7 14v4h5.1c4.1 0 4.1-4 0-4Z', true],
  [88.2, stem], [94.5, bowl], [111.2, wave],
  [135.8, 'M0 6.5H4v1.8C7.6 4.2 15 5.5 15 12.8V22h-4.2v-8.6c0-5.1-6.6-4.9-6.6.2V22H0Z'],
];

export function wordmark(node) {
  const name = document.createElement('span');
  name.textContent = product.name;
  node.replaceChildren(name);
  if (product.name !== 'FlowBlown') return;
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 152 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('fill-rule', 'evenodd');
  for (const [x, d, accent] of glyphs) {
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('transform', `translate(${x} 0)`);
    path.setAttribute('d', d);
    path.setAttribute('fill', accent ? 'var(--accent-text, currentColor)' : 'currentColor');
    svg.append(path);
  }
  node.append(svg);
  node.classList.add('fb-wordmark');
}
