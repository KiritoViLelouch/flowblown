/* Page bodies for the settings window. Shared by screen artboards and concept boards. */
export default function install(PO) {
  const { I, t } = PO;

  PO.themeMini = (th) => `<div class="mini" data-theme="${th}"><div class="mini-desk"></div>
    <div class="mini-win"><div class="mini-tb"><b></b><span></span></div>
      <div class="mini-side"><i class="on"></i><i></i><i></i><i></i><i></i></div>
      <div class="mini-main"><i class="h"></i><i class="r"></i><div class="mini-tiles"><i class="on"></i><i></i><i></i></div><i class="r"></i><i class="r s"></i></div>
    </div></div>`;

  PO.pages = {
    general({ scenario = 'dev', count = 2, compact = false } = {}) {
      const cur = PO.theme;
      const themePick = ['dark', 'light', 'glass'].map(th => `
        <div class="theme-quick ${th === cur ? 'on' : ''}" role="radio" aria-checked="${th === cur}">
          ${PO.themeMini(th)}<div class="tq-label">${I(PO.THEMES[th].icon, 's16')}<span>${t(PO.THEMES[th].name, PO.THEMES[th].zh)}</span>${th === cur ? `<span class="check on" style="margin-left:auto">${I('check')}</span>` : ''}</div>
        </div>`).join('');
      return `
      <header class="page-head"><div class="t-title">${t('General', '通用')}</div>
        <div class="t-desc">${t('Core settings and your preferred working mode.', '核心设置与常用工作方式。')}</div></header>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Candidates', '候选')}</span></div>
        <div class="group">
          <div class="row"><div class="text"><div class="label">${t('Candidates per optimization', '每次候选数量')}</div>
            <div class="t-desc">${t('How many candidates each run returns.', '每次优化返回的候选数量。')}</div></div>
            <div class="ctl">${PO.seg(['1', '2', '3', '4', '5', '6'], count, 'num')}</div></div>
          <div class="row"><div class="text"><div class="label">${t('Two variants from the same model', '同一模型生成两条')}</div>
            <div class="t-desc">${t('The same model returns one concise and one detailed version.', '两条候选固定同一模型：一条简略、一条详细。')}</div></div>
            <div class="ctl">${PO.toggle(true)}</div></div>
        </div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Usage scenario', '使用场景')}</span><span class="t-desc">${t('Default optimization style. You can change it anytime.', '默认优化风格，可随时更改。')}</span></div>
        ${PO.scenarios(scenario)}
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Appearance', '外观')}</span><span class="t-desc">${t('More options in Appearance', '更多选项见“外观”')}</span></div>
        <div class="theme-quick-row">${themePick}</div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Trigger', '触发方式')}</span></div>
        <div class="group">
          <div class="row"><div class="lead">${I('hybrid')}</div><div class="text"><div class="label">${t('Floating entry', '悬浮入口')}</div>
            <div class="t-desc">${t('A small tab appears just outside the field you’re editing. Hybrid docks it to the screen edge when Windows can’t report the field’s outline.', '在正在编辑的输入框外侧显示一个小标签。混合模式下，若 Windows 无法提供输入框轮廓，则停靠在屏幕边缘。')}</div></div>
            <div class="ctl">${PO.seg([t('Beside field', '输入框旁'), t('Docked', '停靠'), `${t('Hybrid', '混合')}<span class="tag">${t('Default', '默认')}</span>`, t('Shortcut only', '仅快捷键')], 2)}</div></div>
          <div class="row"><div class="lead">${I('keyboard')}</div><div class="text"><div class="label">${t('Global shortcut', '全局快捷键')}</div>
            <div class="t-desc">${t('Optimize the selected text from any app.', '在任意应用中优化选中的文本。')}</div></div>
            <div class="ctl"><div class="field" style="min-width:200px">${PO.kbd(['Win', 'Alt', 'O'])}<span class="grow"></span>${I('chevron-right')}</div></div></div>
          <div class="row"><div class="lead">${I('mouse')}</div><div class="text"><div class="label">${t('Mouse side button', '鼠标侧键')}</div>
            <div class="t-desc">${t('Press a side button to optimize the selection.', '按下侧键优化选中内容。')}</div></div>
            <div class="ctl"><div class="field" style="min-width:200px"><span>${t('Forward (XBUTTON2)', '前进键 (XBUTTON2)')}</span><span class="grow"></span>${I('chevron-down')}</div></div></div>
        </div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Voice input', '语音输入')}</span></div>
        <div class="group">
          <div class="row disabled"><div class="lead">${I('mic')}</div><div class="text"><div class="label">${t('Voice input', '语音输入')} ${PO.chip(t('Planned', '规划中'), 'warning')}</div>
            <div class="t-desc">${t('Not available in this version. The microphone stays visible, disabled, in the capsule.', '当前版本尚未提供。胶囊中的麦克风保持可见但不可用。')}</div></div>
            <div class="ctl"><button class="btn ghost sm">${t('See concept', '查看设计')}${I('chevron-right')}</button></div></div>
        </div>
      </section>`;
    },

    appearance() {
      const cur = PO.theme;
      const desc = {
        dark: t('Midnight navy, focused for long sessions.', '午夜海军蓝，适合长时间专注使用。'),
        light: t('Cool white surfaces with strong contrast.', '冷白表面，对比清晰。'),
        glass: t('Translucent layered glass with depth.', '半透明分层玻璃，富有景深。'),
      };
      const cards = ['dark', 'light', 'glass'].map(th => `
        <div class="theme-card ${th === cur ? 'on' : ''}" role="radio" aria-checked="${th === cur}">
          ${PO.themeMini(th)}
          <div class="tc-foot"><span class="radio ${th === cur ? 'on' : ''}"></span>
            <div><div class="label">${t(PO.THEMES[th].name, PO.THEMES[th].zh)} ${th === 'glass' ? PO.chip(t('Flagship', '旗舰'), 'accent') : ''}</div>
            <div class="t-caption" style="margin-top:2px">${desc[th]}</div></div></div>
        </div>`).join('');
      const glassNote = cur === 'glass'
        ? t('Liquid Glass needs Windows “Transparency effects”. When they are off, or the GPU can’t composite, surfaces fall back to an opaque frosted fill with the same layout.', '液态玻璃依赖 Windows“透明效果”。关闭或无法合成时，界面会自动回退为不透明磨砂填充，布局不变。')
        : t('Dark and Light are fully opaque and don’t depend on Windows transparency effects.', '深色与浅色主题完全不透明，不依赖 Windows 透明效果。');
      return `
      <header class="page-head"><div class="t-title">${t('Appearance', '外观')}</div>
        <div class="t-desc">${t('Applies to settings, results, the dot and the capsule. Switches instantly.', '应用于设置、结果、圆点与胶囊，切换即时生效。')}</div></header>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Theme', '主题')}</span></div>
        <div class="theme-cards" role="radiogroup">${cards}</div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Preview', '预览')}</span><span class="t-desc">${t('How floating controls look over other apps', '悬浮控件在其他应用上的效果')}</span></div>
        <div class="preview-stage">
          <div class="ps-host"><div class="ps-line" style="width:72%"></div><div class="ps-line" style="width:58%"></div>
            <div class="ps-text">${t('Summarize this thread and list next steps', '总结这个讨论并列出后续步骤')}<span class="ps-caret"></span></div></div>
          ${PO.dot({ style: 'left:404px; top:96px' })}
          ${PO.dock({ style: 'right:0; top:30px' })}
          <span class="ps-cap" style="left:396px; top:134px">${t('Inline Dot', '行内圆点')}</span>
          <div class="ps-row"><span class="ps-gap"></span><div class="ps-group">${PO.capsule()}<span class="ps-cap">${t('Capsule — after a click', '胶囊 — 点击后')}</span></div></div>
          <span class="ps-cap" style="right:8px; top:76px">${t('Docked Dot', '停靠圆点')}</span>
        </div>
      </section>

      <section class="section">
        <div class="section-head"><span class="t-subtitle">${t('Transparency', '透明效果')}</span></div>
        <div class="notice">${I('info')}<div>${glassNote}</div></div>
      </section>`;
    },
  };
}
