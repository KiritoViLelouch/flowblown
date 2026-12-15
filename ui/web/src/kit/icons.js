/* Prompt Optimizer 2.4 — icon set.
   Grid: 24×24, 2 px safe padding, stroke 1.6 (scales with currentColor), round caps & joins.
   Filled glyphs are prefixed in FILLED. Exported as individual SVGs by scripts/export-icons.mjs. */
export const PO_ICONS = {
  /* brand */
  sparkle: '<path d="M11 5c.6 4.3 3.7 7.4 8 8-4.3.6-7.4 3.7-8 8-.6-4.3-3.7-7.4-8-8 4.3-.6 7.4-3.7 8-8z"/><path d="M19 2c.22 1.6 1.4 2.78 3 3-1.6.22-2.78 1.4-3 3-.22-1.6-1.4-2.78-3-3 1.6-.22 2.78-1.4 3-3z"/>',
  'sparkle-solo': '<path d="M12 3c.7 4.8 4.2 8.3 9 9-4.8.7-8.3 4.2-9 9-.7-4.8-4.2-8.3-9-9 4.8-.7 8.3-4.2 9-9z"/>',

  /* navigation */
  general: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  appearance: '<path d="M12 3a9 9 0 1 0 0 18c1.2 0 1.9-1 1.5-2l-.3-.8c-.4-1.1.4-2.2 1.6-2.2H17a4 4 0 0 0 4-4c0-5-4-9-9-9z"/><circle cx="7.6" cy="11.2" r=".9" fill="currentColor"/><circle cx="10" cy="7.4" r=".9" fill="currentColor"/><circle cx="14.6" cy="7.4" r=".9" fill="currentColor"/>',
  providers: '<path d="M12 3.5 3.5 8 12 12.5 20.5 8 12 3.5z"/><path d="M3.5 12 12 16.5 20.5 12"/><path d="M3.5 16 12 20.5 20.5 16"/>',
  models: '<path d="M12 3 20 7.5v9L12 21l-8-4.5v-9L12 3z"/><path d="M4 7.5 12 12l8-4.5M12 12v9"/>',
  language: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3c2.4 2.6 3.7 5.6 3.7 9s-1.3 6.4-3.7 9c-2.4-2.6-3.7-5.6-3.7-9S9.6 5.6 12 3z"/>',
  profiles: '<rect x="3" y="4.5" width="18" height="15" rx="3"/><circle cx="9" cy="10.5" r="2.3"/><path d="M5.9 16.5c.6-1.6 1.7-2.4 3.1-2.4s2.5.8 3.1 2.4M14.5 10h4M14.5 13.5h3"/>',
  memory: '<ellipse cx="12" cy="6" rx="7" ry="2.8"/><path d="M5 6v12c0 1.5 3.1 2.8 7 2.8s7-1.3 7-2.8V6"/><path d="M5 12c0 1.5 3.1 2.8 7 2.8s7-1.3 7-2.8"/>',
  history: '<path d="M3.6 12a8.4 8.4 0 1 0 2.5-6"/><path d="M3.5 4v4h4"/><path d="M12 7.5V12l3 2"/>',
  privacy: '<path d="M12 3l7.5 3v5.5c0 4.6-3.1 8.2-7.5 9.5-4.4-1.3-7.5-4.9-7.5-9.5V6L12 3z"/><rect x="9" y="11" width="6" height="5" rx="1.2"/><path d="M10.3 11V9.6a1.7 1.7 0 0 1 3.4 0V11"/>',

  /* scenarios */
  code: '<path d="M8.5 8 4.5 12l4 4M15.5 8l4 4-4 4M13.5 5.5l-3 13"/>',
  chat: '<path d="M5 4.5h14a2 2 0 0 1 2 2v8.5a2 2 0 0 1-2 2h-7l-4.5 3.5V17H5a2 2 0 0 1-2-2V6.5a2 2 0 0 1 2-2z"/><path d="M8 10.8h.01M12 10.8h.01M16 10.8h.01" stroke-width="2.2"/>',
  book: '<path d="M12 6.5C10.3 5.2 7.9 4.5 4 4.5v13c3.9 0 6.3.7 8 2 1.7-1.3 4.1-2 8-2v-13c-3.9 0-6.3.7-8 2z"/><path d="M12 6.5v13"/>',
  pen: '<path d="M15.5 4.5l4 4L9 19H5v-4L15.5 4.5z"/><path d="M13.5 6.5l4 4"/>',
  briefcase: '<rect x="3" y="7" width="18" height="12.5" rx="2.5"/><path d="M9 7V5.6A1.6 1.6 0 0 1 10.6 4h2.8A1.6 1.6 0 0 1 15 5.6V7M3 12.5h18M10.5 12.5v1.5h3v-1.5"/>',

  /* actions */
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M9 21h6"/>',
  'mic-off': '<path d="M15 9.5V6a3 3 0 0 0-5.8-1.1M9 9v2a3 3 0 0 0 4.6 2.5"/><path d="M5.5 11a6.5 6.5 0 0 0 10.6 5M18.4 12.4c.07-.45.1-.9.1-1.4M12 17.5V21M9 21h6M4 4l16 16"/>',
  more: '<circle cx="5.5" cy="12" r="1.5" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.5" fill="currentColor" stroke="none"/>',
  close: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
  check: '<path d="M5 12.5l4.2 4.2L19 7"/>',
  'chevron-down': '<path d="M6.5 9.5 12 15l5.5-5.5"/>',
  'chevron-right': '<path d="M9.5 6.5 15 12l-5.5 5.5"/>',
  copy: '<rect x="8.5" y="8.5" width="11.5" height="11.5" rx="2.5"/><path d="M15.5 8.5V6.5a2.5 2.5 0 0 0-2.5-2.5H6.5A2.5 2.5 0 0 0 4 6.5V13a2.5 2.5 0 0 0 2.5 2.5h2"/>',
  refresh: '<path d="M19.5 11A7.6 7.6 0 0 0 6 7.3L4.5 9"/><path d="M4.5 4.5V9H9"/><path d="M4.5 13A7.6 7.6 0 0 0 18 16.7l1.5-1.7"/><path d="M19.5 19.5V15H15"/>',
  edit: '<path d="M15.5 4.5l4 4L9 19H5v-4L15.5 4.5z"/>',
  replace: '<path d="M4 8.5h14l-3.5-3.5"/><path d="M20 15.5H6l3.5 3.5"/>',
  shield: '<path d="M12 3l7.5 3v5.5c0 4.6-3.1 8.2-7.5 9.5-4.4-1.3-7.5-4.9-7.5-9.5V6L12 3z"/><path d="M8.8 12.2l2.2 2.2 4.3-4.4"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.9v.1"/>',
  warning: '<path d="M12 4 2.8 19.5h18.4L12 4z"/><path d="M12 10v4.5M12 17.1v.1"/>',
  keyboard: '<rect x="2.5" y="6" width="19" height="12" rx="2.5"/><path d="M6.5 10h.01M10.2 10h.01M13.8 10h.01M17.5 10h.01M7.5 14h9" stroke-width="1.9"/>',
  mouse: '<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 7v3"/><path d="M3.5 12.5h1.2" />',
  caret: '<path d="M12 4.5v15M9 4.5h6M9 19.5h6"/>',
  'dock-edge': '<rect x="3" y="4.5" width="15" height="15" rx="2.5"/><path d="M21 8v8"/><circle cx="18" cy="12" r="2.2" fill="currentColor" stroke="none"/>',
  'dot-inline': '<path d="M4 8h10M4 12h7"/><path d="M12.5 10v5"/><circle cx="17" cy="16" r="3" fill="currentColor" stroke="none"/>',
  hybrid: '<path d="M4 8h8M4 12h5"/><path d="M10.5 10v5"/><circle cx="14" cy="16" r="2.2" fill="currentColor" stroke="none"/><path d="M21 7v10"/><circle cx="20" cy="12" r="1.6"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.8v1.8M12 19.4v1.8M2.8 12h1.8M19.4 12h1.8M5.5 5.5l1.3 1.3M17.2 17.2l1.3 1.3M5.5 18.5l1.3-1.3M17.2 6.8l1.3-1.3"/>',
  moon: '<path d="M19.5 14.6A8 8 0 0 1 9.4 4.5a8 8 0 1 0 10.1 10.1z"/>',
  glass: '<path d="M12 3.5c3.5 4 6 7.3 6 10.5a6 6 0 0 1-12 0c0-3.2 2.5-6.5 6-10.5z"/><path d="M9.4 14.2a2.6 2.6 0 0 0 2.1 2.6"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.3-4.3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  trash: '<path d="M4.5 7h15M9.5 7V5a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v2M6.5 7l.8 12a1.5 1.5 0 0 0 1.5 1.4h6.4a1.5 1.5 0 0 0 1.5-1.4l.8-12"/>',
  external: '<path d="M14 4h6v6M20 4l-8.5 8.5"/><path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4"/>',
  'eye-off': '<path d="M3.5 12S6.5 6 12 6c1.5 0 2.8.4 3.9 1M20.5 12s-1.1 2.2-3.3 4M9.9 17.7c.7.2 1.4.3 2.1.3 5.5 0 8.5-6 8.5-6"/><path d="M4 4l16 16"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  window: '<rect x="3" y="4.5" width="18" height="15" rx="2.5"/><path d="M3 9h18"/>',
  undo: '<path d="M9 7.5 4.5 12 9 16.5"/><path d="M4.5 12H15a4.5 4.5 0 0 1 0 9h-2"/>',
  layers: '<path d="M12 4 20 8.5 12 13 4 8.5Z"/><path d="M4 12.5 12 17l8-4.5"/><path d="M4 16.5 12 21l8-4.5"/>',
  'win-min': '<path d="M6 12h12" stroke-width="1.2"/>',
  'win-max': '<rect x="6.5" y="6.5" width="11" height="11" rx="1.8" stroke-width="1.2"/>',
  'win-close': '<path d="M7 7l10 10M17 7 7 17" stroke-width="1.2"/>',
};
export const PO_ICONS_FILLED = ['sparkle', 'sparkle-solo'];
