import { PO_ICONS, PO_ICONS_FILLED } from './icons.js';
/* Prompt Optimizer 2.4 — markup builders shared by all artboards.
   Theme comes from ?theme=dark|light|glass (default dark). Lang from ?lang=en|zh. */
export function createBase(theme, lang) {
  const I = (name, cls = '') => {
    const filled = PO_ICONS_FILLED.includes(name) ? ' filled' : '';
    return `<svg class="ico${filled} ${cls}" viewBox="0 0 24 24" aria-hidden="true">${PO_ICONS[name] || ''}</svg>`;
  };

  const THEMES = {
    dark: { name: 'Dark', zh: '深色', icon: 'moon' },
    light: { name: 'Light', zh: '浅色', icon: 'sun' },
    glass: { name: 'Liquid Glass', zh: '液态玻璃', icon: 'glass' },
  };

  // Navigation order follows the concept board; Voice Input is NOT a page (it is a row in General).
  const NAV = [
    { id: 'general', icon: 'general', en: 'General', zh: '通用' },
    { id: 'shortcuts', icon: 'keyboard', en: 'Shortcuts', zh: '快捷键' },
    { id: 'voice', icon: 'mic', en: 'Voice input', zh: '语音输入', planned: true },
    { id: 'providers', icon: 'providers', en: 'Providers', zh: '供应商' },
    { id: 'models', icon: 'models', en: 'Models', zh: '模型' },
    { id: 'profiles', icon: 'profiles', en: 'Prompt Profiles', zh: '提示档案' },
    { id: 'appearance', icon: 'appearance', en: 'Appearance', zh: '外观' },
    { id: 'language', icon: 'language', en: 'Language', zh: '语言' },
    { sep: true, en: 'Personal', zh: '个人' },
    { id: 'memory', icon: 'memory', en: 'Memory Center', zh: '记忆中心' },
    { id: 'privacy', icon: 'privacy', en: 'Privacy', zh: '隐私' },
    { id: 'history', icon: 'history', en: 'History & Advanced', zh: '历史与高级' },
  ];

  const SCENARIOS = [
    { id: 'dev', icon: 'code', en: 'Development', zh: '日常开发', d: 'Coding, bug fixing, agent collaboration', dz: '编程、Bug 修复与智能体协作' },
    { id: 'everyday', icon: 'chat', en: 'Everyday', zh: '日常对话', d: 'Questions, discussion, organizing ideas', dz: '提问、交流与整理想法' },
    { id: 'learn', icon: 'book', en: 'Learning', zh: '学习与知识', d: 'Concepts, study and understanding', dz: '学习概念与理解原理' },
    { id: 'write', icon: 'pen', en: 'Writing', zh: '表达润色', d: 'Emails, copy and natural expression', dz: '邮件、文案与自然表达' },
    { id: 'work', icon: 'briefcase', en: 'Work & Planning', zh: '工作与规划', d: 'Plans, reports and decisions', dz: '方案、计划、报告与决策' },
    { id: 'professional', icon: 'sparkle-solo', en: 'Professional mode', zh: '专业模式', d: 'Industrial, software, game and markets vocabulary', dz: '工业、软件、游戏与金融术语' },
  ];

  const t = (en, zh) => (lang === 'zh' ? zh : en);

  const PO = {
    theme, lang, I, t, THEMES, NAV, SCENARIOS,

    titlebar(crumb = t('Settings', '设置')) {
      return `<div class="titlebar">
        <div class="logo-tile">${I('sparkle-solo')}</div>
        <span class="app-name">Prompt Optimizer</span><span class="crumb">${crumb}</span>
        <span class="spacer"></span>
        <div class="winctl"><button aria-label="Minimize">${I('win-min')}</button><button aria-label="Maximize">${I('win-max')}</button><button class="close" aria-label="Close">${I('win-close')}</button></div>
      </div>`;
    },

    sidebar(active) {
      const items = NAV.map(n => n.sep
        ? `<div class="nav-label t-overline">${t(n.en, n.zh)}</div>`
        : `<div class="nav-item ${n.id === active ? 'active' : ''}" data-nav="${n.id}" role="tab" aria-selected="${n.id === active}">${I(n.icon)}<span>${t(n.en, n.zh)}</span>${n.planned ? `<span class="nav-tag">${t('Planned', '规划中')}</span>` : ''}</div>`).join('');
      return `<nav class="sidebar">${items}<div class="grow"></div>
        <div class="sidebar-foot"><span class="chip neutral">v2.4</span><span class="t-caption">${t('Local · BYOK', '本地 · 自带密钥')}</span></div></nav>`;
    },

    window({ active, body, cls = '', crumb, style = '' }) {
      return `<div class="win ${cls}" style="${style}">${this.titlebar(crumb)}${this.sidebar(active)}<main class="content"><div class="content-scroll">${body}</div></main></div>`;
    },

    toggle(on, disabled) { return `<span class="toggle ${on ? 'on' : ''} ${disabled ? 'disabled' : ''}" role="switch" aria-checked="${!!on}" ${disabled ? 'aria-disabled="true"' : ''}></span>`; },
    check(on) { return `<span class="check ${on ? 'on' : ''}">${on ? I('check') : ''}</span>`; },
    seg(items, on, cls = '') { return `<div class="seg ${cls}" role="radiogroup">${items.map((x, i) => `<button class="${i === on ? 'on' : ''}" role="radio" aria-checked="${i === on}">${x}</button>`).join('')}</div>`; },
    chip(text, tone = 'neutral', icon) { return `<span class="chip ${tone}">${icon ? I(icon) : ''}${text}</span>`; },
    kbd(keys) { return keys.map(k => `<span class="kbd">${k}</span>`).join('<span class="kbd-sep">+</span>'); },

    scenarios(selected = 'dev', opts = {}) {
      return `<div class="scenarios" role="radiogroup">${SCENARIOS.map(s => `
        <div class="scn ${s.id === selected ? 'on' : ''}" role="radio" aria-checked="${s.id === selected}">
          <div class="glyph">${I(s.icon)}</div>
          <div><div class="name">${t(s.en, s.zh)}</div>
          <div class="t-desc" style="margin-top:4px">${t(s.d, s.dz)}</div>
          ${s.id === 'professional' ? `<div class="professional-submodes" role="group" aria-label="${t('Professional domain','专业领域')}">
            ${[['assist','Industrial','工业'],['software','Software','软件开发'],['game','Game','游戏开发'],['quant','Markets & quant','交易与量化']].map(([id,en,zh]) =>
              `<button type="button" class="btn ghost sm" data-act="set_preference" data-args='{"name":"professional_mode","value":"${id}"}' data-professional-mode="${id}">${t(en,zh)}</button>`).join('')}
          </div>` : ''}</div>
          ${s.id === selected ? `<span class="sel check on">${I('check')}</span>` : ''}
        </div>`).join('')}</div>`;
    },

    tip(text, place = 'top', style = '', sub) { return `<div class="tip ${place}" role="tooltip" style="${style}">${text}${sub ? `<span class="sub">${sub}</span>` : ''}</div>`; },

    dot({ state = 'idle', style = '' } = {}) { return `<div class="dot ${state}" style="${style}" role="button" aria-label="${t('Open Prompt Optimizer', '打开 Prompt Optimizer')}"><div class="orb">${I('sparkle-solo')}</div></div>`; },
    /* FINAL resting entry (review 3 + design finalization): icon-only 22 px tab outside the field edge, or docked.
       Hover (400 ms) shows PO.tabTip(); click opens the capsule. Hover never expands anything. */
    tab({ docked = false, dim = false, style = '' } = {}) { return `<span class="cap-peek icon-only ${docked ? 'docked' : ''}" style="${dim ? 'opacity:.55;' : ''}${style}" role="button" tabindex="-1" aria-label="${t('Optimize selection', '优化选中文本')}"><span class="orb">${I('sparkle-solo')}</span></span>`; },
    tabTip() { return `${t('Optimize selection', '优化选中文本')} <span class="kbd">Ctrl</span><span class="kbd-sep">+</span><span class="kbd">Shift</span><span class="kbd-sep">+</span><span class="kbd">Alt</span><span class="kbd-sep">+</span><span class="kbd">P</span>`; },
    dock({ state = 'idle', style = '' } = {}) { return `<div class="dock ${state}" style="${style}" role="button" aria-label="${t('Open Prompt Optimizer', '打开 Prompt Optimizer')}"><div class="orb">${I('sparkle-solo')}</div></div>`; },

    // The expanded capsule: brand · mic (disabled) · Optimize · More · Close. Nothing else.
    // settings:true = the shipped 2.2 capsule (Voice · Optimize · Settings), used by the P2 proposal views.
    capsule({ hover = null, busy = false, style = '', cls = '', settings = false } = {}) {
      const h = k => (hover === k ? ' is-hover' : '');
      const opt = busy
        ? `<button class="opt busy" aria-busy="true"><span class="spinner"></span>${t('Optimizing', '优化中')}</button>`
        : `<button class="opt${h('opt')}">${I('sparkle-solo')}${t('Optimize', '优化')}</button>`;
      return `<div class="capsule glass-fx ${cls}" style="${style}" role="toolbar" aria-label="Prompt Optimizer">
        <div class="brand" aria-hidden="true">${I('sparkle-solo')}</div>
        <span class="sep"></span>
        <button class="cbtn is-disabled${h('mic')}" aria-disabled="true" aria-label="${t('Voice input — planned', '语音输入 — 规划中')}">${I('mic')}<span class="soon"></span></button>
        ${opt}
        ${settings ? `<button class="cbtn${h('settings')}" aria-label="${t('Settings', '设置')}">${I('general')}</button>` : `<button class="cbtn${h('more')}" aria-label="${t('More', '更多')}">${I('more')}</button>`}
        <button class="cbtn${h('close')}" aria-label="${t('Close', '关闭')}">${I('close')}</button>
      </div>`;
    },

    // decorative desktop wallpaper so translucent surfaces have something to transmit
    wallpaper() {
      return `<div class="desk" aria-hidden="true">
        <i class="b1"></i><i class="b2"></i><i class="b3"></i><i class="b4"></i>
        <svg class="ribbons" viewBox="0 0 1600 1000" preserveAspectRatio="none">
          <defs>
            <linearGradient id="rg1" x1="0" x2="1"><stop offset="0" stop-color="var(--rb1)" stop-opacity="0"/><stop offset=".45" stop-color="var(--rb1)"/><stop offset="1" stop-color="var(--rb2)" stop-opacity="0"/></linearGradient>
            <linearGradient id="rg2" x1="0" x2="1"><stop offset="0" stop-color="var(--rb2)" stop-opacity="0"/><stop offset=".6" stop-color="var(--rb2)"/><stop offset="1" stop-color="var(--rb1)" stop-opacity="0"/></linearGradient>
          </defs>
          <path d="M-50 820 C 300 640, 620 980, 980 760 S 1500 520, 1700 620" fill="none" stroke="url(#rg1)" stroke-width="3"/>
          <path d="M-50 860 C 320 700, 640 1000, 1000 800 S 1500 580, 1700 680" fill="none" stroke="url(#rg1)" stroke-width="1.2" opacity=".7"/>
          <path d="M-80 140 C 260 40, 520 260, 860 120 S 1400 -40, 1700 100" fill="none" stroke="url(#rg2)" stroke-width="2"/>
          <circle cx="1280" cy="300" r="190" fill="none" stroke="var(--rb1)" stroke-opacity=".22" stroke-width="22"/>
          <circle cx="260" cy="620" r="120" fill="none" stroke="var(--rb2)" stroke-opacity=".18" stroke-width="14"/>
        </svg>
      </div>`;
    },
  };
  /* ---- Kit QA tooling (review 3). Not product UI. ----
     ?pseudo=1  pseudo-locale: every product-UI string gets accents and ~30 % more length, the classic
                way to find fixed widths before translators or 175 % scaling do.
     ?audit=1   overflow audit: outlines and lists every product-UI element whose content is clipped or
                spills out of its box. Intentional truncation (text-overflow: ellipsis, line clamps) is
                counted separately. render.mjs --audit prints the list per artboard.                   */
  const UI_ROOTS = '.win, .float, .rwin, .capsule, .cap-peek, .toast, [data-audit]';
  const ACC = { a: 'â', e: 'é', i: 'î', o: 'ö', u: 'û', c: 'ç', n: 'ñ', s: 'š', y: 'ý', A: 'Å', E: 'É', I: 'Î', O: 'Ö', U: 'Û', C: 'Ç', N: 'Ñ', S: 'Š' };
  const pseudoText = s => { let k = 0; return s.replace(/[A-Za-z]/g, ch => { const v = 'aeiouAEIOU'.includes(ch); const out = (ACC[ch] || ch) + (v && (k++ % 3 === 0) ? (ACC[ch] || ch) : ''); return out; }); };
  PO.pseudo = root => {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = []; while (w.nextNode()) nodes.push(w.currentNode);
    nodes.forEach(n => { if (n.parentElement.closest(UI_ROOTS) && /[A-Za-z]{2}/.test(n.nodeValue)) n.nodeValue = pseudoText(n.nodeValue); });
  };
  PO.audit = root => {
    const clipped = [], spilled = [], expected = []; let truncated = 0;
    root.querySelectorAll(UI_ROOTS).forEach(r => r.querySelectorAll('*').forEach(el => {
      if (!el.clientWidth || el.closest('svg')) return;
      const cs = getComputedStyle(el); const over = el.scrollWidth - el.clientWidth;
      if (over <= 1) return;
      if (cs.textOverflow === 'ellipsis' || cs.webkitLineClamp !== 'none') { truncated++; return; }
      const d = `${el.tagName.toLowerCase()}.${[...el.classList].join('.')} “${(el.textContent || '').trim().slice(0, 32)}”`;
      if (el.closest('[data-audit="expect-clip"]')) { if (cs.overflowX !== 'visible') expected.push(d); return; }   // deliberate "2.2 today" demos
      if (cs.overflowX === 'hidden' || cs.overflowX === 'clip') { clipped.push(d); el.classList.add('audit-clip'); }
      else if (el.matches('button, .btn, .chip, .fchip, .kbd, .field, .seg button, .guard, .fsel, .applied, .cap-peek')) { spilled.push(d); el.classList.add('audit-clip'); }
    }));
    return { clipped, spilled, truncated, expected };
  };
  PO.propTag = (txt) => `<span class="prop-tag">${txt || t('Proposed', '提议')}</span>`;
  PO.legend = () => `<span class="legend"><span><span class="sw exist"></span>${t('Exists in 2.3', '2.3 已有')}</span><span><span class="sw prop"></span>${t('Proposed', '提议')}</span><span><span class="sw plan"></span>${t('Planned', '规划中')}</span></span>`;
  return PO;
}
