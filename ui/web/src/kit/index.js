import { createBase } from './kit.js';
import privacyBoard from './privacy-board.js';
import optimize from './optimize.js';
import pages from './pages.js';
import pages2 from './pages2.js';
import pages3 from './pages3.js';
export function createKit(theme, lang) {
  const PO = createBase(theme, lang);
  optimize(PO);
  pages(PO);
  pages2(PO);
  pages3(PO);
  privacyBoard(PO);
  return PO;
}
