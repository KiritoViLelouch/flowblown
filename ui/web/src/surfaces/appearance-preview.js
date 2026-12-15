// The same offsets as the kit's Appearance artboard, in CSS pixels.
export function observeAppearancePreview(root) {
  const stage = root.querySelector('.preview-stage');
  if (!stage) return;

  const caret = stage.querySelector('.ps-caret');
  const dot = stage.querySelector('.dot');
  const caption = stage.querySelector('.ps-cap');
  const { fonts, defaultView: view } = stage.ownerDocument;
  const listeners = new AbortController();
  const { signal } = listeners;
  let fontsReady = false;

  function position() {
    if (!fontsReady || signal.aborted || !stage.isConnected) return;
    const bounds = stage.getBoundingClientRect();
    const cursor = caret.getBoundingClientRect();
    const left = cursor.right - bounds.left + 6;
    const top = cursor.bottom - bounds.top + 2;
    dot.style.left = `${left}px`;
    dot.style.top = `${top}px`;
    dot.style.zIndex = '4';
    caption.style.left = `${left - 10}px`;
    caption.style.top = `${top + 34}px`;
  }

  function watchResolution() {
    view.matchMedia(`(resolution: ${view.devicePixelRatio}dppx)`).addEventListener('change', () => {
      position();
      watchResolution();
    }, { once: true, signal });
  }

  const resize = new view.ResizeObserver(position);
  resize.observe(stage);
  resize.observe(caret.parentElement);
  // A translated line can move the caret inside a fixed-size text box.
  // Its width and height stay unchanged, so ResizeObserver alone misses it.
  const text = new view.MutationObserver(position);
  text.observe(caret.parentElement, { subtree: true, characterData: true, childList: true });
  view.addEventListener('resize', position, { signal });
  fonts.addEventListener('loadingdone', position, { signal });
  watchResolution();
  fonts.ready.then(() => {
    fontsReady = true;
    position();
  });

  return () => {
    listeners.abort();
    resize.disconnect();
    text.disconnect();
  };
}
